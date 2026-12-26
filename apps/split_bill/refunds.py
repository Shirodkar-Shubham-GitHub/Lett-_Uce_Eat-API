import uuid
import logging
from decimal import Decimal
from django.db import transaction
from django.utils import timezone

from .models import (
    SplitBillSession,
    SplitPayment,
    SplitRefund,
    SplitPaymentLedger,
    RestaurantSettlement,
    SplitSessionStatus,
    PaymentStatus,
    RefundStatus,
    RefundReason,
    LedgerEntryType,
    ContributionStatus,
    SettlementStatus,
)
from .payments import get_razorpay_client, calculate_ledger_confirmed_total
from .reservations import release_restaurant_reservation

logger = logging.getLogger(__name__)


@transaction.atomic
def process_single_payment_refund(
    payment: SplitPayment,
    reason: str,
    gateway_payment_id: str | None = None
) -> SplitRefund:
    """
    Refunds a single payment attempt directly to the actual payer via Razorpay refund API.
    Updates the ledger with an auditable REFUND entry.
    """
    target_payment_id = gateway_payment_id or payment.gateway_payment_id

    # Check if already refunded
    existing_refund = payment.refunds.filter(status=RefundStatus.SUCCESS).first()
    if existing_refund:
        return existing_refund

    refund = SplitRefund.objects.create(
        payment=payment,
        actual_payer=payment.actual_payer,
        amount=payment.amount,
        currency=payment.currency,
        reason=reason,
        status=RefundStatus.INITIATED
    )

    client = get_razorpay_client()
    is_demo = (
        not client or
        not target_payment_id or
        target_payment_id.startswith("order_split_demo_") or
        target_payment_id.startswith("pay_demo_")
    )

    if not is_demo:
        try:
            rzp_refund = client.payment.refund(
                target_payment_id,
                {
                    "amount": int(round(payment.amount * 100)),
                    "notes": {
                        "split_session_id": str(payment.session_id),
                        "payment_id": str(payment.id),
                        "reason": reason,
                    }
                }
            )
            refund.gateway_refund_id = rzp_refund.get('id')
            refund.status = RefundStatus.SUCCESS
            refund.completed_at = timezone.now()
        except Exception as exc:
            refund.status = RefundStatus.RETRY_PENDING
            refund.failure_details = str(exc)
            refund.retry_count += 1
            refund.save()
            return refund
    else:
        # Mock/Demo mode
        refund.gateway_refund_id = f"rfnd_demo_{uuid.uuid4().hex[:12]}"
        refund.status = RefundStatus.SUCCESS
        refund.completed_at = timezone.now()

    refund.save(update_fields=['gateway_refund_id', 'status', 'completed_at'])

    # Update payment & contribution
    payment.status = PaymentStatus.REFUNDED
    payment.save(update_fields=['status', 'updated_at'])

    contribution = payment.contribution
    if contribution.status == ContributionStatus.PAID:
        contribution.status = ContributionStatus.REFUNDED
        contribution.confirmed_amount = Decimal('0.00')
        contribution.save(update_fields=['status', 'confirmed_amount', 'updated_at'])

    # Append negative entry to Immutable Ledger
    current_ledger_balance = SplitPaymentLedger.objects.filter(
        session=payment.session
    ).order_by('-created_at').first()
    prev_balance = current_ledger_balance.balance_after if current_ledger_balance else Decimal('0.00')
    new_balance = max(Decimal('0.00'), prev_balance - payment.amount)

    SplitPaymentLedger.objects.create(
        session=payment.session,
        payment=payment,
        entry_type=LedgerEntryType.REFUND,
        amount=-payment.amount,
        payer=payment.actual_payer,
        contribution_slot=contribution.slot_number,
        reference=refund.gateway_refund_id or str(refund.id),
        balance_after=new_balance,
        metadata={
            "refund_id": str(refund.id),
            "reason": reason,
            "actual_payer_id": str(payment.actual_payer_id),
        }
    )

    return refund


@transaction.atomic
def initiate_session_refunds(
    session: SplitBillSession,
    reason: str = RefundReason.TIMEOUT_EXPIRY
) -> list[SplitRefund]:
    """
    Initiates full refunds for all successfully confirmed payments of a session.
    Used when a session expires, reservation expires, or restaurant rejects order.
    """
    if session.status != SplitSessionStatus.REFUND_PENDING:
        session.transition_to(
            SplitSessionStatus.REFUND_PENDING,
            reason=f"Initiating full session refunds: {reason}"
        )

    # Release reservation if present
    if hasattr(session, 'reservation'):
        release_restaurant_reservation(session.reservation, reason=f"Refunds initiated: {reason}")

    successful_payments = session.payments.filter(status=PaymentStatus.SUCCESS)
    processed_refunds = []

    for payment in successful_payments:
        refund = process_single_payment_refund(payment=payment, reason=reason)
        processed_refunds.append(refund)

    # Check if all refunds succeeded
    pending_refunds = session.payments.filter(
        status=PaymentStatus.SUCCESS
    ).exclude(refunds__status=RefundStatus.SUCCESS).exists()

    if not pending_refunds:
        session.transition_to(
            SplitSessionStatus.REFUNDED,
            reason="All customer contributions successfully refunded."
        )

    return processed_refunds


def retry_failed_refunds() -> int:
    """
    Background job function to retry any failed or pending refunds with backoff.
    """
    pending_refunds = SplitRefund.objects.filter(
        status__in=[RefundStatus.RETRY_PENDING, RefundStatus.FAILED],
        retry_count__lt=5
    ).select_related('payment', 'payment__session')

    retried_count = 0
    client = get_razorpay_client()

    for refund in pending_refunds:
        payment = refund.payment
        target_payment_id = payment.gateway_payment_id

        if client and target_payment_id and not target_payment_id.startswith("order_split_demo_"):
            try:
                rzp_refund = client.payment.refund(
                    target_payment_id,
                    {"amount": int(round(payment.amount * 100))}
                )
                refund.gateway_refund_id = rzp_refund.get('id')
                refund.status = RefundStatus.SUCCESS
                refund.completed_at = timezone.now()
                refund.save(update_fields=['gateway_refund_id', 'status', 'completed_at'])
                retried_count += 1
            except Exception as exc:
                refund.retry_count += 1
                refund.failure_details = str(exc)
                refund.save(update_fields=['retry_count', 'failure_details'])
        else:
            refund.gateway_refund_id = f"rfnd_retry_demo_{uuid.uuid4().hex[:10]}"
            refund.status = RefundStatus.SUCCESS
            refund.completed_at = timezone.now()
            refund.save(update_fields=['gateway_refund_id', 'status', 'completed_at'])
            retried_count += 1

    return retried_count


@transaction.atomic
def reconcile_split_session(session: SplitBillSession) -> dict:
    """
    Validates financial ledger integrity against recorded payments and session total.
    Returns audit status and discrepancies (if any).
    """
    confirmed_payments_total = sum(
        p.amount for p in session.payments.filter(status=PaymentStatus.SUCCESS)
    )
    refunded_payments_total = sum(
        p.amount for p in session.payments.filter(status=PaymentStatus.REFUNDED)
    )
    ledger_confirmed_total = calculate_ledger_confirmed_total(session)

    expected_net = confirmed_payments_total - refunded_payments_total
    discrepancy = ledger_confirmed_total - expected_net

    is_balanced = (discrepancy == Decimal('0.00'))

    if not is_balanced:
        logger.error(
            f"[RECONCILIATION DISCREPANCY] Session {session.id}: "
            f"Ledger={ledger_confirmed_total}, Payments Net={expected_net}, Discrepancy={discrepancy}"
        )

    return {
        "session_id": str(session.id),
        "status": session.status,
        "total_payable_amount": str(session.total_payable_amount),
        "ledger_confirmed_total": str(ledger_confirmed_total),
        "payments_gross_confirmed": str(confirmed_payments_total),
        "payments_refunded_total": str(refunded_payments_total),
        "net_collected": str(expected_net),
        "is_balanced": is_balanced,
        "discrepancy": str(discrepancy),
    }


@transaction.atomic
def reconcile_restaurant_settlement(session: SplitBillSession) -> RestaurantSettlement:
    """
    Updates or calculates final net restaurant settlement for a completed session.
    """
    settlement = getattr(session, 'settlement', None)
    if not settlement:
        settlement = RestaurantSettlement.objects.create(
            session=session,
            restaurant_id="lett_uce_eat_central",
            gross_collected_amount=session.total_payable_amount,
            net_settlement_amount=session.total_payable_amount,
            settlement_reference=f"SETTLE-{session.id.hex[:10].upper()}",
            settlement_status=SettlementStatus.PENDING
        )

    refunds_sum = abs(
        sum(
            e.amount for e in session.ledger_entries.filter(entry_type=LedgerEntryType.REFUND)
        )
    )

    settlement.gross_collected_amount = session.total_payable_amount
    settlement.refunded_amount = refunds_sum
    settlement.net_settlement_amount = max(Decimal('0.00'), session.total_payable_amount - refunds_sum)
    settlement.settlement_status = SettlementStatus.RECONCILED
    settlement.reconciled_at = timezone.now()
    settlement.save(update_fields=[
        'gross_collected_amount', 'refunded_amount', 'net_settlement_amount',
        'settlement_status', 'reconciled_at', 'updated_at'
    ])

    return settlement
