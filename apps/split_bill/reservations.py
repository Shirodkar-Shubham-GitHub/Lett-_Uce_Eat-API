import uuid
from decimal import Decimal
from datetime import timedelta
from django.db import transaction
from django.utils import timezone

from apps.cart.models import Cart
from apps.menu.models import MenuItem
from .models import (
    SplitBillSession,
    RestaurantReservation,
    SplitSessionStatus,
    ReservationStatus,
    ReservationUnavailableError,
    ReservationExpiredError,
    SessionExpiredError,
    SplitBillValidationError,
)


@transaction.atomic
def request_restaurant_reservation(
    session: SplitBillSession,
    user,
    timeout_minutes: int = 15
) -> RestaurantReservation:
    """
    Validates restaurant inventory and menu item availability atomically,
    creates a temporary reservation, freezes the checkout snapshot, and
    transitions the session to READY_FOR_PAYMENT / COLLECTING.
    """
    if session.host != user:
        raise SplitBillValidationError("Only the session host can request restaurant reservation.")

    if session.is_expired():
        session.transition_to(SplitSessionStatus.EXPIRED, reason="Session expired.")
        raise SessionExpiredError("Split Bill session has expired.")

    # Only allowed from DRAFT or LOCKED
    if session.status not in [SplitSessionStatus.DRAFT, SplitSessionStatus.LOCKED]:
        raise SplitBillValidationError(
            f"Cannot request reservation for session in {session.status} status."
        )

    # Check for existing active reservation
    if hasattr(session, 'reservation'):
        existing_res = session.reservation
        if existing_res.is_active():
            return existing_res
        elif existing_res.status == ReservationStatus.CONFIRMED and not existing_res.is_active():
            existing_res.status = ReservationStatus.EXPIRED
            existing_res.save(update_fields=['status', 'updated_at'])

    # Step 1: Transition to RESERVATION_PENDING
    if session.status == SplitSessionStatus.DRAFT:
        session.transition_to(SplitSessionStatus.LOCKED, reason="Locking before reservation.")
    session.transition_to(SplitSessionStatus.RESERVATION_PENDING, reason="Requesting reservation.")

    # Step 2: Atomic inventory & availability validation
    cart_items = Cart.objects.filter(
        user=session.host,
        is_deleted=False
    ).select_related('menu_item')

    if not cart_items.exists():
        session.transition_to(SplitSessionStatus.FAILED, reason="Cart items were removed.")
        raise ReservationUnavailableError("Host cart has no items to reserve.")

    # Lock menu items in database to prevent race conditions during reservation
    menu_item_ids = [item.menu_item_id for item in cart_items if item.menu_item_id]
    locked_menu_items = {
        mi.id: mi for mi in MenuItem.objects.select_for_update().filter(id__in=menu_item_ids)
    }

    cart_snapshot_items = []
    recalculated_total = Decimal('0.00')

    for item in cart_items:
        menu_item = locked_menu_items.get(item.menu_item_id)
        if not menu_item or menu_item.is_deleted or not menu_item.is_available:
            item_name = menu_item.name if menu_item else "Unknown Item"
            session.transition_to(
                SplitSessionStatus.FAILED,
                reason=f"Item '{item_name}' is currently unavailable."
            )
            raise ReservationUnavailableError(
                f"Item '{item_name}' is unavailable and cannot be reserved."
            )

        item_price = Decimal(str(menu_item.price))
        qty = item.quantity
        line_total = item_price * Decimal(str(qty))
        recalculated_total += line_total

        cart_snapshot_items.append({
            "menu_item_id": menu_item.id,
            "name": menu_item.name,
            "unit_price": str(item_price),
            "quantity": qty,
            "total_price": str(line_total),
            "slug": menu_item.slug,
        })

    # Step 3: Validate price consistency against frozen total
    if recalculated_total != session.total_payable_amount:
        session.transition_to(
            SplitSessionStatus.FAILED,
            reason="Menu prices have changed since session draft."
        )
        raise ReservationUnavailableError(
            f"Cart total changed from ₹{session.total_payable_amount} to ₹{recalculated_total}. "
            "Please recreate the Split Bill with updated prices."
        )

    # Step 4: Create reservation record
    reservation_ref = f"RES-{uuid.uuid4().hex[:10].upper()}"
    now = timezone.now()
    expires_at = now + timedelta(minutes=timeout_minutes)

    reservation, created = RestaurantReservation.objects.update_or_create(
        session=session,
        defaults={
            "restaurant_id": "lett_uce_eat_central",
            "reservation_reference": reservation_ref,
            "reserved_cart_snapshot": {
                "items": cart_snapshot_items,
                "total_amount": str(recalculated_total),
                "frozen_at": now.isoformat(),
            },
            "status": ReservationStatus.CONFIRMED,
            "expires_at": expires_at,
            "confirmed_at": now,
            "released_at": None,
            "rejection_reason": None,
        }
    )

    # Step 5: Enable Split Bill payment collection
    session.transition_to(
        SplitSessionStatus.READY_FOR_PAYMENT,
        reason="Restaurant reservation confirmed."
    )
    return reservation


@transaction.atomic
def release_restaurant_reservation(
    reservation: RestaurantReservation,
    reason: str = ""
) -> RestaurantReservation:
    """
    Atomically releases a temporary restaurant reservation.
    """
    if reservation.status == ReservationStatus.CONFIRMED:
        reservation.status = ReservationStatus.RELEASED
        reservation.released_at = timezone.now()
        reservation.rejection_reason = reason
        reservation.save(update_fields=['status', 'released_at', 'rejection_reason', 'updated_at'])
    return reservation


def validate_reservation_active(session: SplitBillSession) -> RestaurantReservation:
    """
    Checks that the session has an active, non-expired restaurant reservation.
    """
    if not hasattr(session, 'reservation'):
        raise ReservationUnavailableError("No restaurant reservation exists for this session.")

    reservation = session.reservation
    if not reservation.is_active():
        if reservation.status == ReservationStatus.CONFIRMED and timezone.now() >= reservation.expires_at:
            reservation.status = ReservationStatus.EXPIRED
            reservation.save(update_fields=['status', 'updated_at'])
        raise ReservationExpiredError(
            f"Restaurant reservation {reservation.reservation_reference} has expired or is invalid "
            f"(Status: {reservation.status})."
        )
    return reservation
