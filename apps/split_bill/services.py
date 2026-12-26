import secrets
from decimal import Decimal
from datetime import timedelta
from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from apps.cart.models import Cart
from apps.menu.models import MenuItem
from apps.orders.models import Order, OrderStatus

from .models import (
    SplitBillSession,
    SplitContribution,
    SplitBillInvitation,
    RestaurantReservation,
    RestaurantSettlement,
    SplitPaymentLedger,
    SplitSessionStatus,
    SplitType,
    ContributionStatus,
    ReservationStatus,
    SettlementStatus,
    LedgerEntryType,
    RefundReason,
    InvalidStateTransitionError,
    SplitBillError,
    SessionExpiredError,
    ReservationExpiredError,
    ReservationUnavailableError,
    SlotAlreadyClaimedError,
    OverpaymentError,
    SplitBillValidationError,
)
from .qr import (
    generate_qr_token,
    get_session_by_qr_token,
    get_qr_resolve_url,
)
from .reservations import (
    request_restaurant_reservation,
    release_restaurant_reservation,
    validate_reservation_active,
)
from .payments import (
    get_razorpay_client,
    calculate_ledger_confirmed_total,
    claim_contribution_slot,
    initiate_contribution_payment,
    confirm_gateway_payment,
    process_razorpay_webhook,
)
from .refunds import (
    process_single_payment_refund,
    initiate_session_refunds,
    retry_failed_refunds,
    reconcile_split_session,
    reconcile_restaurant_settlement,
)


# =====================================================================
# QUERY SELECTOR HELPERS
# =====================================================================

def get_active_session_for_user(user):
    """Returns any active SplitBillSession where the user is host."""
    terminal_statuses = [
        SplitSessionStatus.COMPLETED,
        SplitSessionStatus.EXPIRED,
        SplitSessionStatus.CANCELLED,
        SplitSessionStatus.REFUNDED,
        SplitSessionStatus.FAILED,
    ]
    return SplitBillSession.objects.filter(
        host=user
    ).exclude(status__in=terminal_statuses).first()


def get_session_by_id(session_id, select_related_host=True):
    qs = SplitBillSession.objects.all()
    if select_related_host:
        qs = qs.select_related('host')
    return qs.filter(id=session_id).first()


def get_session_contributions(session):
    return session.contributions.all().select_related('assigned_participant', 'claimed_by').order_by('slot_number')


def get_session_payments(session):
    return session.payments.all().select_related('actual_payer', 'contribution').order_by('-created_at')


def get_session_ledger_entries(session):
    return session.ledger_entries.all().select_related('payer').order_by('created_at')


# =====================================================================
# SESSION CREATION & MANAGEMENT
# =====================================================================

def calculate_equal_allocations(total_amount: Decimal, participant_count: int) -> list[Decimal]:
    """
    Distributes total amount equally across participant_count slots,
    handling odd paise remainders without any loss or floating point errors.
    """
    total_paise = int(round(total_amount * 100))
    base_paise = total_paise // participant_count
    remainder_paise = total_paise % participant_count

    allocations = []
    for i in range(participant_count):
        slot_paise = base_paise + (1 if i < remainder_paise else 0)
        allocations.append(Decimal(slot_paise) / Decimal('100.00'))
    return allocations


@transaction.atomic
def create_split_session(
    host,
    split_type: str = SplitType.EQUAL,
    participant_count: int = 2,
    custom_allocations: list[Decimal] | None = None,
    timeout_minutes: int = 30
) -> SplitBillSession:
    """
    Creates a new Split Bill session for the host's current active cart.
    """
    if participant_count < 2 or participant_count > 4:
        raise SplitBillValidationError("Participant count must be between 2 and 4.")

    active_session = get_active_session_for_user(host)
    if active_session:
        raise SplitBillValidationError(
            f"Host already has an active Split Bill session ({active_session.id}). "
            f"Cancel or complete it before creating a new one."
        )

    cart_items = Cart.objects.filter(user=host, is_deleted=False).select_related('menu_item')
    if not cart_items.exists():
        raise SplitBillValidationError("Your cart is empty. Add items before creating a Split Bill.")

    total_amount = Decimal('0.00')
    for item in cart_items:
        if not item.menu_item or not item.menu_item.is_available or item.menu_item.is_deleted:
            raise SplitBillValidationError(
                f"Item '{item.menu_item.name if item.menu_item else 'Unknown'}' is not available."
            )
        total_amount += Decimal(str(item.menu_item.price)) * Decimal(str(item.quantity))

    if total_amount <= Decimal('0.00'):
        raise SplitBillValidationError("Cart total must be greater than zero.")

    if split_type == SplitType.EQUAL:
        allocations = calculate_equal_allocations(total_amount, participant_count)
    elif split_type == SplitType.CUSTOM:
        if not custom_allocations or len(custom_allocations) != participant_count:
            raise SplitBillValidationError(
                f"Custom split requires exactly {participant_count} allocation amounts."
            )
        allocations = [Decimal(str(a)) for a in custom_allocations]
        for a in allocations:
            if a <= Decimal('0.00'):
                raise SplitBillValidationError("Each contribution allocation must be greater than zero.")
        if sum(allocations) != total_amount:
            raise SplitBillValidationError(
                f"Sum of allocations (₹{sum(allocations)}) must match total payable amount (₹{total_amount})."
            )
    else:
        raise SplitBillValidationError(f"Invalid split type: {split_type}")

    checkout_ref = f"SPLIT-CHK-{secrets.token_hex(8).upper()}"
    qr_token = generate_qr_token()
    now = timezone.now()
    expires_at = now + timedelta(minutes=timeout_minutes)

    session = SplitBillSession.objects.create(
        host=host,
        checkout_reference=checkout_ref,
        total_payable_amount=total_amount,
        currency='INR',
        split_type=split_type,
        participant_count=participant_count,
        status=SplitSessionStatus.DRAFT,
        qr_token=qr_token,
        expires_at=expires_at
    )

    for i, amount in enumerate(allocations, start=1):
        SplitContribution.objects.create(
            session=session,
            slot_number=i,
            assigned_participant=host if i == 1 else None,
            allocated_amount=amount,
            confirmed_amount=Decimal('0.00'),
            status=ContributionStatus.PENDING
        )

    return session


@transaction.atomic
def update_draft_allocations(
    session: SplitBillSession,
    user,
    split_type: str,
    participant_count: int,
    custom_allocations: list[Decimal] | None = None
) -> SplitBillSession:
    """Updates contribution allocations while the session is still in DRAFT."""
    if session.host != user:
        raise SplitBillValidationError("Only the session host can modify split allocations.")

    if session.status != SplitSessionStatus.DRAFT:
        raise InvalidStateTransitionError("Allocations can only be modified while in DRAFT status.")

    if participant_count < 2 or participant_count > 4:
        raise SplitBillValidationError("Participant count must be between 2 and 4.")

    if split_type == SplitType.EQUAL:
        allocations = calculate_equal_allocations(session.total_payable_amount, participant_count)
    elif split_type == SplitType.CUSTOM:
        if not custom_allocations or len(custom_allocations) != participant_count:
            raise SplitBillValidationError(
                f"Custom split requires exactly {participant_count} allocation amounts."
            )
        allocations = [Decimal(str(a)) for a in custom_allocations]
        for a in allocations:
            if a <= Decimal('0.00'):
                raise SplitBillValidationError("Allocations must be strictly positive.")
        if sum(allocations) != session.total_payable_amount:
            raise SplitBillValidationError(
                f"Sum of allocations (₹{sum(allocations)}) must match total (₹{session.total_payable_amount})."
            )
    else:
        raise SplitBillValidationError(f"Invalid split type: {split_type}")

    session.contributions.all().delete()
    for i, amount in enumerate(allocations, start=1):
        SplitContribution.objects.create(
            session=session,
            slot_number=i,
            assigned_participant=session.host if i == 1 else None,
            allocated_amount=amount,
            confirmed_amount=Decimal('0.00'),
            status=ContributionStatus.PENDING
        )

    session.split_type = split_type
    session.participant_count = participant_count
    session.save(update_fields=['split_type', 'participant_count', 'updated_at'])
    return session


@transaction.atomic
def lock_split_session(session: SplitBillSession, user) -> SplitBillSession:
    """Locks the session allocations so that participants can be invited."""
    if session.host != user:
        raise SplitBillValidationError("Only the session host can lock the session.")

    if session.is_expired():
        session.transition_to(SplitSessionStatus.EXPIRED, reason="Session expired before locking.")
        raise SessionExpiredError("Split Bill session has expired.")

    session.transition_to(SplitSessionStatus.LOCKED, reason="Host locked split allocations.")
    return session


@transaction.atomic
def cancel_split_session(session: SplitBillSession, user, reason: str = "") -> SplitBillSession:
    """Cancels an active Split Bill session."""
    if session.host != user and not getattr(user, 'is_staff', False):
        raise SplitBillValidationError("Only the host or an administrator can cancel this session.")

    if session.status in [SplitSessionStatus.COMPLETED, SplitSessionStatus.REFUNDED]:
        raise SplitBillValidationError(f"Cannot cancel session in {session.status} status.")

    if hasattr(session, 'reservation'):
        release_restaurant_reservation(session.reservation, reason=f"Session cancelled: {reason}")

    confirmed_payments = session.payments.filter(status='SUCCESS').exists()
    if confirmed_payments:
        session.transition_to(
            SplitSessionStatus.REFUND_PENDING,
            reason=f"Session cancelled with paid contributions: {reason}"
        )
        initiate_session_refunds(session, reason=RefundReason.SESSION_CANCELLED)
    else:
        session.transition_to(
            SplitSessionStatus.CANCELLED,
            reason=f"Session cancelled: {reason}"
        )

    session.contributions.filter(status=ContributionStatus.PENDING).update(
        status=ContributionStatus.CANCELLED
    )
    return session


# =====================================================================
# PARTICIPANTS & INVITATIONS
# =====================================================================

@transaction.atomic
def generate_invitation(
    session: SplitBillSession,
    user,
    slot_number: int | None = None,
    target_email: str | None = None,
    timeout_minutes: int = 30
) -> SplitBillInvitation:
    """Generates a secure participant invitation token."""
    if session.host != user:
        raise SplitBillValidationError("Only the host can generate participant invitations.")

    if session.is_expired():
        raise SessionExpiredError("Cannot generate invitations for an expired session.")

    if slot_number is not None:
        slot = session.contributions.filter(slot_number=slot_number).first()
        if not slot:
            raise SplitBillValidationError(f"Slot {slot_number} does not exist in this session.")
        if slot.assigned_participant and slot.assigned_participant != user:
            raise SplitBillValidationError(f"Slot {slot_number} is already assigned to another participant.")

    invite_token = secrets.token_urlsafe(32)
    expires_at = timezone.now() + timedelta(minutes=timeout_minutes)

    invitation = SplitBillInvitation.objects.create(
        session=session,
        invite_token=invite_token,
        target_email=target_email,
        slot_number=slot_number,
        expires_at=expires_at
    )
    return invitation


@transaction.atomic
def join_split_session(invite_token: str, user) -> tuple[SplitBillSession, SplitContribution]:
    """Allows a participant to join a Split Bill session via invite token."""
    invitation = SplitBillInvitation.objects.select_related('session').filter(
        invite_token=invite_token
    ).first()

    if not invitation:
        raise SplitBillValidationError("Invalid invitation token.")

    if not invitation.is_valid():
        raise SplitBillValidationError("This invitation token has expired or has already been used.")

    session = invitation.session

    if session.is_expired():
        raise SessionExpiredError("The Split Bill session has expired.")

    existing_slot = session.contributions.filter(assigned_participant=user).first()
    if existing_slot:
        invitation.is_used = True
        invitation.used_by = user
        invitation.save(update_fields=['is_used', 'used_by'])
        return session, existing_slot

    target_slot = None
    if invitation.slot_number:
        slot = session.contributions.filter(
            slot_number=invitation.slot_number,
            assigned_participant__isnull=True
        ).first()
        if slot:
            target_slot = slot

    if not target_slot:
        target_slot = session.contributions.filter(
            assigned_participant__isnull=True
        ).order_by('slot_number').first()

    if not target_slot:
        raise SplitBillValidationError("All participant slots for this session have already been filled.")

    target_slot.assigned_participant = user
    target_slot.save(update_fields=['assigned_participant', 'updated_at'])

    invitation.is_used = True
    invitation.used_by = user
    invitation.save(update_fields=['is_used', 'used_by'])

    return session, target_slot


def get_session_progress(session: SplitBillSession) -> dict:
    """Calculates the exact real-time progress of a Split Bill session."""
    total_slots = session.participant_count
    contributions = list(session.contributions.all())

    confirmed_amount = sum(c.confirmed_amount for c in contributions)
    total_amount = session.total_payable_amount
    remaining_amount = max(Decimal('0.00'), total_amount - confirmed_amount)

    settled_slots = sum(1 for c in contributions if c.status == ContributionStatus.PAID)
    is_fully_paid = (
        settled_slots == total_slots and
        confirmed_amount >= total_amount
    )

    if total_amount > Decimal('0.00'):
        payment_percentage = int(round((confirmed_amount / total_amount) * 100))
    else:
        payment_percentage = 0

    return {
        "session_id": str(session.id),
        "status": session.status,
        "total_amount": f"{total_amount:.2f}",
        "confirmed_amount": f"{confirmed_amount:.2f}",
        "remaining_amount": f"{remaining_amount:.2f}",
        "settled_slots": settled_slots,
        "total_slots": total_slots,
        "progress": f"{settled_slots}/{total_slots}",
        "payment_percentage": payment_percentage,
        "is_fully_paid": is_fully_paid,
        "is_expired": session.is_expired(),
    }


# =====================================================================
# ORDER FINALIZATION
# =====================================================================

@transaction.atomic
def finalize_order_for_session(session: SplitBillSession) -> list[Order]:
    """Finalizes the restaurant order once the Split Bill session is FULLY_PAID."""
    locked_session = SplitBillSession.objects.select_for_update().get(id=session.id)

    if locked_session.status == SplitSessionStatus.COMPLETED:
        return list(Order.objects.filter(razorpay_order_id=locked_session.checkout_reference))

    if locked_session.status not in [SplitSessionStatus.FULLY_PAID, SplitSessionStatus.FINALIZING]:
        raise InvalidStateTransitionError(
            f"Cannot finalize order: Session {locked_session.id} is in status {locked_session.status}."
        )

    if locked_session.status == SplitSessionStatus.FULLY_PAID:
        locked_session.transition_to(
            SplitSessionStatus.FINALIZING,
            reason="Atomically starting order creation."
        )

    if not hasattr(locked_session, 'reservation'):
        locked_session.transition_to(
            SplitSessionStatus.FAILED,
            reason="No reservation attached to session."
        )
        initiate_session_refunds(locked_session, reason=RefundReason.RESTAURANT_REJECTED)
        raise ReservationExpiredError("Missing restaurant reservation during order finalization.")

    reservation = locked_session.reservation
    if not reservation.is_active():
        locked_session.transition_to(
            SplitSessionStatus.FAILED,
            reason="Reservation expired before finalization."
        )
        initiate_session_refunds(locked_session, reason=RefundReason.RESERVATION_EXPIRED)
        raise ReservationExpiredError("Restaurant reservation expired before order finalization.")

    confirmed_ledger = calculate_ledger_confirmed_total(locked_session)
    if confirmed_ledger != locked_session.total_payable_amount:
        locked_session.transition_to(
            SplitSessionStatus.FAILED,
            reason=f"Ledger balance (₹{confirmed_ledger}) does not match frozen total (₹{locked_session.total_payable_amount})."
        )
        initiate_session_refunds(locked_session, reason=RefundReason.PARTIAL_FAILURE)
        raise SplitBillValidationError("Financial reconciliation failed: Amount mismatch.")

    snapshot = reservation.reserved_cart_snapshot or {}
    items_data = snapshot.get("items", [])

    created_orders = []
    order_summary_text = ""

    for item_info in items_data:
        menu_item = MenuItem.objects.filter(id=item_info.get("menu_item_id")).first()
        qty = item_info.get("quantity", 1)
        price = Decimal(str(item_info.get("total_price", "0.00")))

        order = Order.objects.create(
            user=locked_session.host,
            dish=menu_item,
            quantity=qty,
            total_price=price,
            status=OrderStatus.CONFIRMED,
            razorpay_order_id=locked_session.checkout_reference,
            razorpay_payment_id=f"SPLIT-{locked_session.id.hex[:10].upper()}",
            razorpay_signature=f"SIG-{locked_session.id.hex[:10].upper()}"
        )
        created_orders.append(order)
        order_summary_text += f"- {order.dish.name if order.dish else 'Item'} (Qty: {order.quantity}) - ₹{order.total_price}\n"

    reservation.status = ReservationStatus.CONSUMED
    reservation.save(update_fields=['status', 'updated_at'])

    Cart.objects.filter(user=locked_session.host, is_deleted=False).update(is_deleted=True)

    settlement_ref = f"SETTLE-{locked_session.id.hex[:10].upper()}"
    RestaurantSettlement.objects.update_or_create(
        session=locked_session,
        defaults={
            "restaurant_id": reservation.restaurant_id,
            "gross_collected_amount": locked_session.total_payable_amount,
            "gateway_fee_amount": Decimal('0.00'),
            "refunded_amount": Decimal('0.00'),
            "net_settlement_amount": locked_session.total_payable_amount,
            "settlement_reference": settlement_ref,
            "settlement_status": SettlementStatus.SETTLED,
            "reconciled_at": timezone.now(),
        }
    )

    locked_session.finalized_order_reference = locked_session.checkout_reference
    locked_session.save(update_fields=['finalized_order_reference'])
    locked_session.transition_to(
        SplitSessionStatus.COMPLETED,
        reason="Restaurant order successfully created and confirmed."
    )

    try:
        participant_emails = set()
        if locked_session.host.email:
            participant_emails.add(locked_session.host.email)

        for p in locked_session.payments.filter(status='SUCCESS').select_related('actual_payer'):
            if p.actual_payer and p.actual_payer.email:
                participant_emails.add(p.actual_payer.email)

        if participant_emails and getattr(settings, 'EMAIL_HOST_USER', None):
            subject = "Your Lett'uce Eat Split Bill Order is Confirmed!"
            message = f"""
            Hello!

            Great news! All shares for your Split Bill order have been paid and confirmed.
            The restaurant order has been placed successfully!

            Order Reference: {locked_session.checkout_reference}
            Total Amount: ₹{locked_session.total_payable_amount}

            Items:
            {order_summary_text}

            Thank you for dining with Lett'uce Eat!
            """
            for email in participant_emails:
                EmailMessage(
                    subject,
                    message,
                    settings.EMAIL_HOST_USER,
                    [email]
                ).send(fail_silently=True)
    except Exception:
        pass

    return created_orders
