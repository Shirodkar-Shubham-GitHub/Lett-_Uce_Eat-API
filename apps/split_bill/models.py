import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class SplitBillError(Exception):
    """Base exception for split bill domain errors."""
    pass


class InvalidStateTransitionError(SplitBillError):
    """Raised when an illegal state transition is attempted on a Split Bill model."""
    pass


class SessionExpiredError(SplitBillError):
    """Raised when an action is attempted on an expired split bill session."""
    pass


class ReservationExpiredError(SplitBillError):
    """Raised when attempting an operation requiring an active reservation."""
    pass


class ReservationUnavailableError(SplitBillError):
    """Raised when restaurant inventory or reservation cannot be secured."""
    pass


class SlotAlreadyClaimedError(SplitBillError):
    """Raised when a contribution slot is already locked/claimed by another participant."""
    pass


class OverpaymentError(SplitBillError):
    """Raised when a payment attempt would exceed the frozen payable amount."""
    pass


class SplitBillValidationError(SplitBillError):
    """Raised when business validation rules fail."""
    pass


class SplitSessionStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Draft'
    LOCKED = 'LOCKED', 'Locked'
    RESERVATION_PENDING = 'RESERVATION_PENDING', 'Reservation Pending'
    READY_FOR_PAYMENT = 'READY_FOR_PAYMENT', 'Ready For Payment'
    COLLECTING = 'COLLECTING', 'Collecting'
    PARTIALLY_PAID = 'PARTIALLY_PAID', 'Partially Paid'
    FULLY_PAID = 'FULLY_PAID', 'Fully Paid'
    FINALIZING = 'FINALIZING', 'Finalizing'
    COMPLETED = 'COMPLETED', 'Completed'
    EXPIRED = 'EXPIRED', 'Expired'
    CANCELLED = 'CANCELLED', 'Cancelled'
    REFUND_PENDING = 'REFUND_PENDING', 'Refund Pending'
    REFUNDED = 'REFUNDED', 'Refunded'
    FAILED = 'FAILED', 'Failed'


class SplitType(models.TextChoices):
    EQUAL = 'EQUAL', 'Equal'
    CUSTOM = 'CUSTOM', 'Custom'


class ContributionStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending'
    CLAIMED = 'CLAIMED', 'Claimed'
    PAID = 'PAID', 'Paid'
    CANCELLED = 'CANCELLED', 'Cancelled'
    REFUNDED = 'REFUNDED', 'Refunded'


class ReservationStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending'
    CONFIRMED = 'CONFIRMED', 'Confirmed'
    RELEASED = 'RELEASED', 'Released'
    CONSUMED = 'CONSUMED', 'Consumed'
    EXPIRED = 'EXPIRED', 'Expired'
    REJECTED = 'REJECTED', 'Rejected'


class PaymentStatus(models.TextChoices):
    INITIATED = 'INITIATED', 'Initiated'
    PENDING = 'PENDING', 'Pending'
    SUCCESS = 'SUCCESS', 'Success'
    FAILED = 'FAILED', 'Failed'
    REFUNDED = 'REFUNDED', 'Refunded'
    EXPIRED = 'EXPIRED', 'Expired'


class LedgerEntryType(models.TextChoices):
    COLLECTION = 'COLLECTION', 'Collection'
    ALLOCATION = 'ALLOCATION', 'Allocation'
    REFUND = 'REFUND', 'Refund'
    ADJUSTMENT = 'ADJUSTMENT', 'Adjustment'
    SETTLEMENT = 'SETTLEMENT', 'Settlement'


class RefundReason(models.TextChoices):
    TIMEOUT_EXPIRY = 'TIMEOUT_EXPIRY', 'Timeout Expiry'
    RESERVATION_EXPIRED = 'RESERVATION_EXPIRED', 'Reservation Expired'
    RESTAURANT_REJECTED = 'RESTAURANT_REJECTED', 'Restaurant Rejected'
    SESSION_CANCELLED = 'SESSION_CANCELLED', 'Session Cancelled'
    OVERPAYMENT_REVERSAL = 'OVERPAYMENT_REVERSAL', 'Overpayment Reversal'
    PARTIAL_FAILURE = 'PARTIAL_FAILURE', 'Partial Failure'


class RefundStatus(models.TextChoices):
    INITIATED = 'INITIATED', 'Initiated'
    SUCCESS = 'SUCCESS', 'Success'
    FAILED = 'FAILED', 'Failed'
    RETRY_PENDING = 'RETRY_PENDING', 'Retry Pending'


class SettlementStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending'
    SETTLED = 'SETTLED', 'Settled'
    ON_HOLD = 'ON_HOLD', 'On Hold'
    RECONCILED = 'RECONCILED', 'Reconciled'


class SplitBillSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='hosted_split_sessions'
    )
    checkout_reference = models.CharField(max_length=255, db_index=True)
    total_payable_amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    split_type = models.CharField(
        max_length=10,
        choices=SplitType.choices,
        default=SplitType.EQUAL
    )
    participant_count = models.PositiveSmallIntegerField(default=2)
    status = models.CharField(
        max_length=25,
        choices=SplitSessionStatus.choices,
        default=SplitSessionStatus.DRAFT,
        db_index=True
    )
    qr_token = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    finalized_order_reference = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    VALID_TRANSITIONS = {
        SplitSessionStatus.DRAFT: [
            SplitSessionStatus.LOCKED,
            SplitSessionStatus.CANCELLED
        ],
        SplitSessionStatus.LOCKED: [
            SplitSessionStatus.RESERVATION_PENDING,
            SplitSessionStatus.CANCELLED,
            SplitSessionStatus.EXPIRED
        ],
        SplitSessionStatus.RESERVATION_PENDING: [
            SplitSessionStatus.READY_FOR_PAYMENT,
            SplitSessionStatus.FAILED,
            SplitSessionStatus.CANCELLED,
            SplitSessionStatus.EXPIRED
        ],
        SplitSessionStatus.READY_FOR_PAYMENT: [
            SplitSessionStatus.COLLECTING,
            SplitSessionStatus.CANCELLED,
            SplitSessionStatus.EXPIRED,
            SplitSessionStatus.REFUND_PENDING
        ],
        SplitSessionStatus.COLLECTING: [
            SplitSessionStatus.PARTIALLY_PAID,
            SplitSessionStatus.FULLY_PAID,
            SplitSessionStatus.CANCELLED,
            SplitSessionStatus.EXPIRED,
            SplitSessionStatus.REFUND_PENDING
        ],
        SplitSessionStatus.PARTIALLY_PAID: [
            SplitSessionStatus.FULLY_PAID,
            SplitSessionStatus.CANCELLED,
            SplitSessionStatus.EXPIRED,
            SplitSessionStatus.REFUND_PENDING
        ],
        SplitSessionStatus.FULLY_PAID: [
            SplitSessionStatus.FINALIZING,
            SplitSessionStatus.REFUND_PENDING,
            SplitSessionStatus.FAILED
        ],
        SplitSessionStatus.FINALIZING: [
            SplitSessionStatus.COMPLETED,
            SplitSessionStatus.REFUND_PENDING,
            SplitSessionStatus.FAILED
        ],
        SplitSessionStatus.COMPLETED: [],
        SplitSessionStatus.EXPIRED: [
            SplitSessionStatus.REFUND_PENDING,
            SplitSessionStatus.FAILED
        ],
        SplitSessionStatus.CANCELLED: [
            SplitSessionStatus.REFUND_PENDING
        ],
        SplitSessionStatus.REFUND_PENDING: [
            SplitSessionStatus.REFUNDED,
            SplitSessionStatus.FAILED
        ],
        SplitSessionStatus.REFUNDED: [],
        SplitSessionStatus.FAILED: [
            SplitSessionStatus.REFUND_PENDING
        ],
    }

    class Meta:
        verbose_name = "Split Bill Session"
        verbose_name_plural = "Split Bill Sessions"
        ordering = ['-created_at']

    def __str__(self):
        return f"SplitSession {self.id} ({self.status}) - ₹{self.total_payable_amount}"

    def is_expired(self):
        return timezone.now() >= self.expires_at

    def can_transition_to(self, new_status):
        allowed = self.VALID_TRANSITIONS.get(self.status, [])
        return new_status in allowed

    def transition_to(self, new_status, reason=""):
        if not self.can_transition_to(new_status):
            raise InvalidStateTransitionError(
                f"Cannot transition SplitBillSession {self.id} from {self.status} to {new_status}."
                + (f" Reason: {reason}" if reason else "")
            )
        self.status = new_status
        self.save(update_fields=['status', 'updated_at'])


class SplitContribution(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        SplitBillSession,
        on_delete=models.CASCADE,
        related_name='contributions'
    )
    slot_number = models.PositiveSmallIntegerField()
    assigned_participant = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_split_contributions'
    )
    allocated_amount = models.DecimalField(max_digits=10, decimal_places=2)
    confirmed_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00')
    )
    status = models.CharField(
        max_length=20,
        choices=ContributionStatus.choices,
        default=ContributionStatus.PENDING,
        db_index=True
    )
    claim_expires_at = models.DateTimeField(null=True, blank=True)
    claimed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='claimed_contributions'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Split Contribution"
        verbose_name_plural = "Split Contributions"
        unique_together = ('session', 'slot_number')
        ordering = ['slot_number']

    def __str__(self):
        return f"Slot {self.slot_number} of Session {self.session_id}: ₹{self.allocated_amount} ({self.status})"

    def is_claim_active(self):
        if self.status == ContributionStatus.CLAIMED and self.claim_expires_at:
            return timezone.now() < self.claim_expires_at
        return False


class SplitBillInvitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        SplitBillSession,
        on_delete=models.CASCADE,
        related_name='invitations'
    )
    invite_token = models.CharField(max_length=64, unique=True, db_index=True)
    target_email = models.EmailField(null=True, blank=True)
    slot_number = models.PositiveSmallIntegerField(null=True, blank=True)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    used_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='accepted_split_invitations'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Split Bill Invitation"
        verbose_name_plural = "Split Bill Invitations"

    def is_valid(self):
        return not self.is_used and timezone.now() < self.expires_at


class RestaurantReservation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.OneToOneField(
        SplitBillSession,
        on_delete=models.CASCADE,
        related_name='reservation'
    )
    restaurant_id = models.CharField(max_length=100, default='lett_uce_eat_kitchen')
    reservation_reference = models.CharField(max_length=100, unique=True, db_index=True)
    reserved_cart_snapshot = models.JSONField(default=dict)
    status = models.CharField(
        max_length=20,
        choices=ReservationStatus.choices,
        default=ReservationStatus.PENDING,
        db_index=True
    )
    expires_at = models.DateTimeField(db_index=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Restaurant Reservation"
        verbose_name_plural = "Restaurant Reservations"

    def is_active(self):
        return self.status == ReservationStatus.CONFIRMED and timezone.now() < self.expires_at


class SplitPayment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        SplitBillSession,
        on_delete=models.CASCADE,
        related_name='payments'
    )
    contribution = models.ForeignKey(
        SplitContribution,
        on_delete=models.CASCADE,
        related_name='payments'
    )
    actual_payer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='split_payments_made'
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    gateway_order_id = models.CharField(max_length=255, db_index=True)
    gateway_payment_id = models.CharField(max_length=255, null=True, blank=True, db_index=True)
    gateway_signature = models.CharField(max_length=255, null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.INITIATED,
        db_index=True
    )
    failure_reason = models.TextField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=255, unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Split Payment"
        verbose_name_plural = "Split Payments"
        ordering = ['-created_at']

    def __str__(self):
        return f"Payment {self.id} - ₹{self.amount} by {self.actual_payer_id} ({self.status})"


class SplitPaymentLedger(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        SplitBillSession,
        on_delete=models.CASCADE,
        related_name='ledger_entries'
    )
    payment = models.ForeignKey(
        SplitPayment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ledger_entries'
    )
    entry_type = models.CharField(
        max_length=20,
        choices=LedgerEntryType.choices
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    payer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    contribution_slot = models.PositiveSmallIntegerField(null=True, blank=True)
    reference = models.CharField(max_length=255)
    balance_after = models.DecimalField(max_digits=10, decimal_places=2)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Split Payment Ledger Entry"
        verbose_name_plural = "Split Payment Ledger Entries"
        ordering = ['created_at']

    def __str__(self):
        return f"Ledger {self.entry_type}: ₹{self.amount} (Balance: ₹{self.balance_after})"


class SplitWebhookEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_id = models.CharField(max_length=255, unique=True, db_index=True)
    event_type = models.CharField(max_length=100)
    payload = models.JSONField()
    processed_successfully = models.BooleanField(default=False)
    error_message = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Split Webhook Event"
        verbose_name_plural = "Split Webhook Events"


class SplitRefund(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(
        SplitPayment,
        on_delete=models.CASCADE,
        related_name='refunds'
    )
    actual_payer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='split_refunds'
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default='INR')
    gateway_refund_id = models.CharField(max_length=255, null=True, blank=True, db_index=True)
    reason = models.CharField(max_length=30, choices=RefundReason.choices)
    status = models.CharField(
        max_length=20,
        choices=RefundStatus.choices,
        default=RefundStatus.INITIATED,
        db_index=True
    )
    failure_details = models.TextField(null=True, blank=True)
    retry_count = models.PositiveSmallIntegerField(default=0)
    initiated_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Split Refund"
        verbose_name_plural = "Split Refunds"
        ordering = ['-initiated_at']

    def __str__(self):
        return f"Refund {self.id} for Payment {self.payment_id}: ₹{self.amount} ({self.status})"


class RestaurantSettlement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.OneToOneField(
        SplitBillSession,
        on_delete=models.CASCADE,
        related_name='settlement'
    )
    restaurant_id = models.CharField(max_length=100, default='lett_uce_eat_kitchen')
    gross_collected_amount = models.DecimalField(max_digits=10, decimal_places=2)
    gateway_fee_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    refunded_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    net_settlement_amount = models.DecimalField(max_digits=10, decimal_places=2)
    settlement_reference = models.CharField(max_length=100, unique=True, db_index=True)
    settlement_status = models.CharField(
        max_length=20,
        choices=SettlementStatus.choices,
        default=SettlementStatus.PENDING
    )
    reconciled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Restaurant Settlement"
        verbose_name_plural = "Restaurant Settlements"

    def __str__(self):
        return f"Settlement {self.settlement_reference}: Net ₹{self.net_settlement_amount} ({self.settlement_status})"
