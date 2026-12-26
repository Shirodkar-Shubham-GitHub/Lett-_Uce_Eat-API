import logging
from django.utils import timezone
try:
    from celery import shared_task
except ImportError:
    def shared_task(func):
        return func

from .models import (
    SplitBillSession,
    SplitContribution,
    RestaurantReservation,
    SplitSessionStatus,
    ContributionStatus,
    PaymentStatus,
    ReservationStatus,
    RefundReason,
)
from .refunds import initiate_session_refunds, retry_failed_refunds
from .reservations import release_restaurant_reservation
from .services import finalize_order_for_session

logger = logging.getLogger(__name__)


@shared_task
def expire_stale_sessions() -> int:
    """
    Finds active sessions that have passed expires_at.
    Cancels uncollected sessions or triggers refunds if partially collected.
    """
    now = timezone.now()
    active_statuses = [
        SplitSessionStatus.DRAFT,
        SplitSessionStatus.LOCKED,
        SplitSessionStatus.RESERVATION_PENDING,
        SplitSessionStatus.READY_FOR_PAYMENT,
        SplitSessionStatus.COLLECTING,
        SplitSessionStatus.PARTIALLY_PAID,
    ]

    stale_sessions = SplitBillSession.objects.filter(
        status__in=active_statuses,
        expires_at__lte=now
    )

    expired_count = 0
    for session in stale_sessions:
        logger.info(f"Expiring stale SplitBillSession {session.id}")
        has_paid = session.payments.filter(status=PaymentStatus.SUCCESS).exists()
        if has_paid:
            initiate_session_refunds(session, reason=RefundReason.TIMEOUT_EXPIRY)
        else:
            session.transition_to(
                SplitSessionStatus.EXPIRED,
                reason="Session timeout reached with no confirmed payments."
            )
            session.contributions.filter(status=ContributionStatus.PENDING).update(
                status=ContributionStatus.CANCELLED
            )
            if hasattr(session, 'reservation'):
                release_restaurant_reservation(session.reservation, reason="Session expired.")
        expired_count += 1

    return expired_count


@shared_task
def expire_stale_reservations() -> int:
    """Finds active reservations that have passed expires_at and marks them EXPIRED."""
    now = timezone.now()
    expired_reservations = RestaurantReservation.objects.filter(
        status=ReservationStatus.CONFIRMED,
        expires_at__lte=now
    )

    count = 0
    for res in expired_reservations:
        logger.warning(f"Restaurant reservation {res.reservation_reference} expired.")
        res.status = ReservationStatus.EXPIRED
        res.save(update_fields=['status', 'updated_at'])
        count += 1
    return count


@shared_task
def release_expired_contribution_claims() -> int:
    """Releases slot locks for participants whose payment claims timed out without completion."""
    now = timezone.now()
    expired_claims = SplitContribution.objects.filter(
        status=ContributionStatus.CLAIMED,
        claim_expires_at__lte=now
    )

    count = 0
    for slot in expired_claims:
        has_success_payment = slot.payments.filter(status=PaymentStatus.SUCCESS).exists()
        if not has_success_payment:
            slot.status = ContributionStatus.PENDING
            slot.claim_expires_at = None
            slot.claimed_by = None
            slot.save(update_fields=['status', 'claim_expires_at', 'claimed_by', 'updated_at'])
            count += 1
    return count


@shared_task
def reconcile_stuck_finalizations() -> int:
    """Recovers sessions stuck in FULLY_PAID or FINALIZING states."""
    stuck_sessions = SplitBillSession.objects.filter(
        status__in=[SplitSessionStatus.FULLY_PAID, SplitSessionStatus.FINALIZING]
    )

    count = 0
    for session in stuck_sessions:
        try:
            finalize_order_for_session(session)
            count += 1
        except Exception as exc:
            logger.error(f"Error finalizing stuck session {session.id}: {str(exc)}")
    return count


@shared_task
def run_all_split_bill_maintenance_tasks() -> dict:
    """
    Master runner for all Split Bill maintenance background jobs.
    Can be run via cron, Celery, or management command.
    """
    expired_sessions = expire_stale_sessions()
    expired_reservations = expire_stale_reservations()
    released_claims = release_expired_contribution_claims()
    finalized_orders = reconcile_stuck_finalizations()
    retried_refunds = retry_failed_refunds()

    return {
        "expired_sessions": expired_sessions,
        "expired_reservations": expired_reservations,
        "released_claims": released_claims,
        "finalized_orders": finalized_orders,
        "retried_refunds": retried_refunds,
    }
