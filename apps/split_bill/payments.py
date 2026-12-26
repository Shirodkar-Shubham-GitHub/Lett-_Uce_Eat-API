import hmac
import hashlib
import json
import uuid
from decimal import Decimal
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
import razorpay

from .models import (
    SplitBillSession,
    SplitContribution,
    SplitPayment,
    SplitPaymentLedger,
    SplitWebhookEvent,
    SplitSessionStatus,
    ContributionStatus,
    PaymentStatus,
    LedgerEntryType,
    RefundReason,
    SplitBillValidationError,
    SessionExpiredError,
    SlotAlreadyClaimedError,
    OverpaymentError,
)
from .reservations import validate_reservation_active


def get_razorpay_client():
    is_configured = (
        bool(getattr(settings, 'RAZORPAY_KEY_ID', None)) and
        bool(getattr(settings, 'RAZORPAY_KEY_SECRET', None)) and
        settings.RAZORPAY_KEY_SECRET not in ("", "your-razorpay-key-secret", "your_razorpay_secret")
    )
    if is_configured:
        return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
    return None


def calculate_ledger_confirmed_total(session):
    """
    Computes verified collected net total directly from immutable ledger:
    Collections minus Refunds.
    """
    collections = SplitPaymentLedger.objects.filter(
        session=session,
        entry_type=LedgerEntryType.COLLECTION
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    refunds = SplitPaymentLedger.objects.filter(
        session=session,
        entry_type=LedgerEntryType.REFUND
    ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

    return collections - abs(refunds)


@transaction.atomic
def claim_contribution_slot(
    session_id: uuid.UUID,
    slot_number: int,
    user,
    claim_timeout_minutes: int = 10
) -> tuple[SplitBillSession, SplitContribution]:
    """
    Atomically claims a contribution slot with select_for_update.
    Prevents race conditions where two participants try to pay the same slot simultaneously.
    """
    session = SplitBillSession.objects.select_for_update().get(id=session_id)

    if session.is_expired():
        session.transition_to(SplitSessionStatus.EXPIRED, reason="Session expired.")
        raise SessionExpiredError("Split Bill session has expired.")

    if session.status not in [
        SplitSessionStatus.READY_FOR_PAYMENT,
        SplitSessionStatus.COLLECTING,
        SplitSessionStatus.PARTIALLY_PAID
    ]:
        raise SplitBillValidationError(
            f"Cannot make payments for session in {session.status} status."
        )

    # Validate reservation
    validate_reservation_active(session)

    # Lock contribution
    contribution = session.contributions.select_for_update().filter(slot_number=slot_number).first()
    if not contribution:
        raise SplitBillValidationError(f"Contribution slot {slot_number} not found.")

    if contribution.status == ContributionStatus.PAID:
        raise SplitBillValidationError(f"Slot {slot_number} has already been paid.")

    # Check if claimed by someone else and claim is still active
    now = timezone.now()
    if (
        contribution.status == ContributionStatus.CLAIMED and
        contribution.claim_expires_at and
        contribution.claim_expires_at > now and
        contribution.claimed_by != user
    ):
        raise SlotAlreadyClaimedError(
            f"Slot {slot_number} is currently being paid by another participant. "
            f"Please wait until their attempt completes or choose another slot."
        )

    # Check that confirmed collections + this slot amount <= total payable amount
    current_confirmed = calculate_ledger_confirmed_total(session)
    if current_confirmed + contribution.allocated_amount > session.total_payable_amount:
        raise OverpaymentError(
            f"Paying slot {slot_number} (₹{contribution.allocated_amount}) would exceed "
            f"remaining payable amount (₹{session.total_payable_amount - current_confirmed})."
        )

    # Mark slot as CLAIMED
    claim_expiry = now + timedelta(minutes=claim_timeout_minutes)
    contribution.status = ContributionStatus.CLAIMED
    contribution.claim_expires_at = claim_expiry
    contribution.claimed_by = user
    contribution.save(update_fields=['status', 'claim_expires_at', 'claimed_by', 'updated_at'])

    if session.status == SplitSessionStatus.READY_FOR_PAYMENT:
        session.transition_to(SplitSessionStatus.COLLECTING, reason="First payment attempt initiated.")

    return session, contribution


def initiate_contribution_payment(
    session_id: uuid.UUID,
    slot_number: int,
    user,
    idempotency_key: str | None = None
) -> dict:
    """
    Step 1: Atomically locks and claims the slot.
    Step 2: Outside the DB lock, initiates an external Razorpay Order for that slot's amount.
    Step 3: Saves the SplitPayment record with the gateway order id.
    """
    session, contribution = claim_contribution_slot(
        session_id=session_id,
        slot_number=slot_number,
        user=user
    )

    amount_paise = int(round(contribution.allocated_amount * 100))
    idempotency_key = idempotency_key or f"PAY-{session.id}-{slot_number}-{uuid.uuid4().hex[:8]}"

    client = get_razorpay_client()
    gateway_order_id = ""

    if client:
        try:
            rzp_order = client.order.create({
                "amount": amount_paise,
                "currency": "INR",
                "payment_capture": 1,
                "notes": {
                    "split_session_id": str(session.id),
                    "slot_number": slot_number,
                    "payer_id": str(user.id),
                }
            })
            gateway_order_id = rzp_order['id']
        except Exception as rzp_err:
            if settings.DEBUG:
                gateway_order_id = f"order_split_demo_{uuid.uuid4().hex[:12]}"
            else:
                # Release claim if gateway fails
                contribution.status = ContributionStatus.PENDING
                contribution.claim_expires_at = None
                contribution.claimed_by = None
                contribution.save(update_fields=['status', 'claim_expires_at', 'claimed_by', 'updated_at'])
                raise SplitBillValidationError(f"Razorpay order creation failed: {str(rzp_err)}")
    else:
        gateway_order_id = f"order_split_demo_{uuid.uuid4().hex[:12]}"

    payment = SplitPayment.objects.create(
        session=session,
        contribution=contribution,
        actual_payer=user,
        amount=contribution.allocated_amount,
        currency='INR',
        gateway_order_id=gateway_order_id,
        status=PaymentStatus.INITIATED,
        idempotency_key=idempotency_key
    )

    return {
        "payment_id": str(payment.id),
        "gateway_order_id": gateway_order_id,
        "amount": str(payment.amount),
        "currency": payment.currency,
        "slot_number": slot_number,
        "assigned_participant": (
            contribution.assigned_participant.username
            if contribution.assigned_participant else None
        ),
        "actual_payer": user.username,
        "is_covering_another": (
            contribution.assigned_participant is not None and
            contribution.assigned_participant != user
        ),
        "status": payment.status,
        "claim_expires_at": contribution.claim_expires_at.isoformat() if contribution.claim_expires_at else None,
    }


@transaction.atomic
def confirm_gateway_payment(
    gateway_order_id: str,
    gateway_payment_id: str,
    gateway_signature: str,
    user=None,
    is_webhook: bool = False
) -> SplitPayment:
    """
    Confirms an individual contributor's payment, updates the contribution slot,
    appends an entry to the immutable payment ledger, and reconciles session completion.
    """
    from .services import finalize_order_for_session

    payment = SplitPayment.objects.select_for_update().filter(
        gateway_order_id=gateway_order_id
    ).select_related('session', 'contribution', 'actual_payer').first()

    if not payment:
        raise SplitBillValidationError(f"No payment found for gateway order {gateway_order_id}.")

    # Idempotency check: if already confirmed, return safely
    if payment.status == PaymentStatus.SUCCESS:
        return payment

    session = payment.session
    contribution = payment.contribution

    # Signature verification
    client = get_razorpay_client()
    is_demo = (
        not client or
        str(gateway_order_id).startswith("order_split_demo_") or
        str(gateway_payment_id).startswith("pay_demo_") or
        str(gateway_signature).startswith("sig_demo_")
    )
    if client and not is_demo:
        try:
            client.utility.verify_payment_signature({
                'razorpay_order_id': gateway_order_id,
                'razorpay_payment_id': gateway_payment_id,
                'razorpay_signature': gateway_signature
            })
        except razorpay.errors.SignatureVerificationError:
            payment.status = PaymentStatus.FAILED
            payment.failure_reason = "Signature verification failed"
            payment.save(update_fields=['status', 'failure_reason', 'updated_at'])
            contribution.status = ContributionStatus.PENDING
            contribution.claim_expires_at = None
            contribution.save(update_fields=['status', 'claim_expires_at', 'updated_at'])
            raise SplitBillValidationError("Razorpay signature verification failed.")

    # Recheck overpayment against ledger
    current_confirmed = calculate_ledger_confirmed_total(session)
    if current_confirmed + payment.amount > session.total_payable_amount:
        # Overpayment detected - record as failed and flag for refund
        payment.status = PaymentStatus.FAILED
        payment.failure_reason = "Overpayment prevented by ledger"
        payment.save(update_fields=['status', 'failure_reason', 'updated_at'])
        from .refunds import process_single_payment_refund
        process_single_payment_refund(
            payment=payment,
            reason=RefundReason.OVERPAYMENT_REVERSAL,
            gateway_payment_id=gateway_payment_id
        )
        raise OverpaymentError("Overpayment detected. Payment has been rejected and queued for reversal.")

    # 1. Update Payment
    payment.gateway_payment_id = gateway_payment_id
    payment.gateway_signature = gateway_signature
    payment.status = PaymentStatus.SUCCESS
    payment.save(update_fields=[
        'gateway_payment_id', 'gateway_signature', 'status', 'updated_at'
    ])

    # 2. Update Contribution slot
    contribution.confirmed_amount = payment.amount
    contribution.status = ContributionStatus.PAID
    contribution.claim_expires_at = None
    contribution.save(update_fields=[
        'confirmed_amount', 'status', 'claim_expires_at', 'updated_at'
    ])

    # 3. Append to Immutable Ledger
    new_balance = current_confirmed + payment.amount
    SplitPaymentLedger.objects.create(
        session=session,
        payment=payment,
        entry_type=LedgerEntryType.COLLECTION,
        amount=payment.amount,
        payer=payment.actual_payer,
        contribution_slot=contribution.slot_number,
        reference=gateway_payment_id,
        balance_after=new_balance,
        metadata={
            "gateway_order_id": gateway_order_id,
            "is_webhook": is_webhook,
        }
    )

    # 4. Check Session Completion
    unpaid_slots = session.contributions.exclude(status=ContributionStatus.PAID).count()
    if unpaid_slots == 0 and new_balance >= session.total_payable_amount:
        session.transition_to(
            SplitSessionStatus.FULLY_PAID,
            reason="All contribution slots successfully confirmed."
        )
        # Atomically trigger restaurant order finalization
        finalize_order_for_session(session)
    else:
        if session.status != SplitSessionStatus.PARTIALLY_PAID:
            session.transition_to(
                SplitSessionStatus.PARTIALLY_PAID,
                reason="Slot paid; awaiting remaining participants."
            )

    return payment


@transaction.atomic
def process_razorpay_webhook(raw_body: bytes, signature: str) -> dict:
    """
    Securely processes Razorpay webhooks.
    Validates webhook signature, deduplicates event ID, and reconciles payment.
    """
    webhook_secret = getattr(settings, 'RAZORPAY_WEBHOOK_SECRET', '') or getattr(settings, 'RAZORPAY_KEY_SECRET', '')

    if webhook_secret:
        computed_signature = hmac.new(
            webhook_secret.encode('utf-8'),
            raw_body,
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(computed_signature, signature):
            raise SplitBillValidationError("Invalid webhook signature.")

    try:
        data = json.loads(raw_body.decode('utf-8'))
    except Exception as e:
        raise SplitBillValidationError(f"Invalid JSON payload: {str(e)}")

    event_id = data.get('event_id') or data.get('id') or f"evt_{uuid.uuid4().hex[:12]}"
    event_type = data.get('event', '')

    # Deduplicate event
    existing_event = SplitWebhookEvent.objects.filter(event_id=event_id).first()
    if existing_event and existing_event.processed_successfully:
        return {"status": "duplicate_event_already_processed", "event_id": event_id}

    webhook_record, _ = SplitWebhookEvent.objects.get_or_create(
        event_id=event_id,
        defaults={
            "event_type": event_type,
            "payload": data,
            "processed_successfully": False
        }
    )

    try:
        if event_type in ['payment.captured', 'order.paid']:
            payload = data.get('payload', {})
            payment_entity = payload.get('payment', {}).get('entity', {})
            gateway_order_id = payment_entity.get('order_id')
            gateway_payment_id = payment_entity.get('id')
            gateway_signature = ""

            if gateway_order_id and gateway_payment_id:
                confirm_gateway_payment(
                    gateway_order_id=gateway_order_id,
                    gateway_payment_id=gateway_payment_id,
                    gateway_signature=gateway_signature,
                    is_webhook=True
                )

        webhook_record.processed_successfully = True
        webhook_record.save(update_fields=['processed_successfully'])
        return {"status": "success", "event_id": event_id}

    except Exception as exc:
        webhook_record.error_message = str(exc)
        webhook_record.save(update_fields=['error_message'])
        raise
