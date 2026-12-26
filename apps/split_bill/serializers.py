from rest_framework import serializers
from .models import (
    SplitBillSession,
    SplitContribution,
    SplitBillInvitation,
    RestaurantReservation,
    SplitPayment,
    SplitPaymentLedger,
    SplitRefund,
    RestaurantSettlement,
    SplitType,
)


class SplitContributionSerializer(serializers.ModelSerializer):
    assigned_participant_username = serializers.CharField(
        source='assigned_participant.username',
        read_only=True,
        default=None
    )
    claimed_by_username = serializers.CharField(
        source='claimed_by.username',
        read_only=True,
        default=None
    )
    is_claim_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = SplitContribution
        fields = [
            'id',
            'slot_number',
            'assigned_participant',
            'assigned_participant_username',
            'allocated_amount',
            'confirmed_amount',
            'status',
            'is_claim_active',
            'claim_expires_at',
            'claimed_by',
            'claimed_by_username',
            'created_at',
            'updated_at',
        ]


class SplitBillInvitationSerializer(serializers.ModelSerializer):
    class Meta:
        model = SplitBillInvitation
        fields = [
            'id',
            'invite_token',
            'target_email',
            'slot_number',
            'expires_at',
            'is_used',
            'created_at',
        ]


class RestaurantReservationSerializer(serializers.ModelSerializer):
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = RestaurantReservation
        fields = [
            'id',
            'reservation_reference',
            'restaurant_id',
            'status',
            'is_active',
            'expires_at',
            'confirmed_at',
            'released_at',
            'rejection_reason',
            'reserved_cart_snapshot',
        ]


class SplitBillSessionSerializer(serializers.ModelSerializer):
    host_username = serializers.CharField(source='host.username', read_only=True)
    contributions = SplitContributionSerializer(many=True, read_only=True)
    reservation = RestaurantReservationSerializer(read_only=True)
    is_expired = serializers.BooleanField(read_only=True)
    qr_resolve_url = serializers.SerializerMethodField()

    class Meta:
        model = SplitBillSession
        fields = [
            'id',
            'host',
            'host_username',
            'checkout_reference',
            'total_payable_amount',
            'currency',
            'split_type',
            'participant_count',
            'status',
            'qr_token',
            'qr_resolve_url',
            'expires_at',
            'is_expired',
            'finalized_order_reference',
            'contributions',
            'reservation',
            'created_at',
            'updated_at',
        ]

    def get_qr_resolve_url(self, obj):
        request = self.context.get('request')
        relative_path = f"/api/split-bill/qr/{obj.qr_token}/"
        if request:
            return request.build_absolute_uri(relative_path)
        return relative_path


class SplitPaymentSerializer(serializers.ModelSerializer):
    actual_payer_username = serializers.CharField(source='actual_payer.username', read_only=True)
    slot_number = serializers.IntegerField(source='contribution.slot_number', read_only=True)

    class Meta:
        model = SplitPayment
        fields = [
            'id',
            'session',
            'contribution',
            'slot_number',
            'actual_payer',
            'actual_payer_username',
            'amount',
            'currency',
            'gateway_order_id',
            'gateway_payment_id',
            'status',
            'failure_reason',
            'idempotency_key',
            'created_at',
            'updated_at',
        ]


class SplitPaymentLedgerSerializer(serializers.ModelSerializer):
    payer_username = serializers.CharField(source='payer.username', read_only=True, default=None)

    class Meta:
        model = SplitPaymentLedger
        fields = [
            'id',
            'session',
            'payment',
            'entry_type',
            'amount',
            'payer',
            'payer_username',
            'contribution_slot',
            'reference',
            'balance_after',
            'metadata',
            'created_at',
        ]


class SplitRefundSerializer(serializers.ModelSerializer):
    actual_payer_username = serializers.CharField(source='actual_payer.username', read_only=True)

    class Meta:
        model = SplitRefund
        fields = [
            'id',
            'payment',
            'actual_payer',
            'actual_payer_username',
            'amount',
            'currency',
            'gateway_refund_id',
            'reason',
            'status',
            'failure_details',
            'retry_count',
            'initiated_at',
            'completed_at',
        ]


class RestaurantSettlementSerializer(serializers.ModelSerializer):
    class Meta:
        model = RestaurantSettlement
        fields = [
            'id',
            'session',
            'restaurant_id',
            'gross_collected_amount',
            'gateway_fee_amount',
            'refunded_amount',
            'net_settlement_amount',
            'settlement_reference',
            'settlement_status',
            'reconciled_at',
            'created_at',
            'updated_at',
        ]


class CreateSessionRequestSerializer(serializers.Serializer):
    split_type = serializers.ChoiceField(choices=SplitType.choices, default=SplitType.EQUAL)
    participant_count = serializers.IntegerField(min_value=2, max_value=4, default=2)
    custom_allocations = serializers.ListField(
        child=serializers.DecimalField(max_digits=10, decimal_places=2),
        required=False,
        allow_empty=True
    )


class UpdateAllocationsRequestSerializer(serializers.Serializer):
    split_type = serializers.ChoiceField(choices=SplitType.choices)
    participant_count = serializers.IntegerField(min_value=2, max_value=4)
    custom_allocations = serializers.ListField(
        child=serializers.DecimalField(max_digits=10, decimal_places=2),
        required=False,
        allow_empty=True
    )


class InitiatePaymentRequestSerializer(serializers.Serializer):
    slot_number = serializers.IntegerField(min_value=1, max_value=4)
    idempotency_key = serializers.CharField(max_length=255, required=False, allow_blank=True)


class ConfirmPaymentRequestSerializer(serializers.Serializer):
    razorpay_order_id = serializers.CharField(max_length=255, required=True)
    razorpay_payment_id = serializers.CharField(max_length=255, required=True)
    razorpay_signature = serializers.CharField(max_length=255, required=True)


class JoinSessionRequestSerializer(serializers.Serializer):
    invite_token = serializers.CharField(max_length=64, required=True)
