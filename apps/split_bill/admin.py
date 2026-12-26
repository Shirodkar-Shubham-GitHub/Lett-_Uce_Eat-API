from django.contrib import admin
from .models import (
    SplitBillSession,
    SplitContribution,
    SplitBillInvitation,
    RestaurantReservation,
    SplitPayment,
    SplitPaymentLedger,
    SplitRefund,
    SplitWebhookEvent,
    RestaurantSettlement,
)


class SplitContributionInline(admin.TabularInline):
    model = SplitContribution
    extra = 0
    fields = ('slot_number', 'assigned_participant', 'allocated_amount', 'confirmed_amount', 'status', 'claimed_by')
    readonly_fields = ('slot_number',)


class RestaurantReservationInline(admin.StackedInline):
    model = RestaurantReservation
    extra = 0
    readonly_fields = ('reservation_reference', 'expires_at', 'confirmed_at', 'released_at')


@admin.register(SplitBillSession)
class SplitBillSessionAdmin(admin.ModelAdmin):
    list_display = ('id', 'host', 'total_payable_amount', 'split_type', 'participant_count', 'status', 'expires_at', 'created_at')
    list_filter = ('status', 'split_type', 'created_at')
    search_fields = ('id', 'checkout_reference', 'qr_token', 'host__username')
    readonly_fields = ('id', 'qr_token', 'created_at', 'updated_at')
    inlines = [SplitContributionInline, RestaurantReservationInline]


@admin.register(SplitContribution)
class SplitContributionAdmin(admin.ModelAdmin):
    list_display = ('id', 'session', 'slot_number', 'assigned_participant', 'allocated_amount', 'confirmed_amount', 'status', 'claimed_by')
    list_filter = ('status', 'slot_number')
    search_fields = ('session__id', 'assigned_participant__username')


@admin.register(SplitBillInvitation)
class SplitBillInvitationAdmin(admin.ModelAdmin):
    list_display = ('id', 'session', 'invite_token', 'slot_number', 'target_email', 'is_used', 'used_by', 'expires_at')
    list_filter = ('is_used', 'expires_at')
    search_fields = ('invite_token', 'target_email', 'session__id')


@admin.register(RestaurantReservation)
class RestaurantReservationAdmin(admin.ModelAdmin):
    list_display = ('id', 'session', 'restaurant_id', 'reservation_reference', 'status', 'expires_at', 'confirmed_at', 'released_at')
    list_filter = ('status', 'restaurant_id')
    search_fields = ('reservation_reference', 'session__id')


@admin.register(SplitPayment)
class SplitPaymentAdmin(admin.ModelAdmin):
    list_display = ('id', 'session', 'actual_payer', 'amount', 'currency', 'gateway_order_id', 'gateway_payment_id', 'status', 'created_at')
    list_filter = ('status', 'currency', 'created_at')
    search_fields = ('gateway_order_id', 'gateway_payment_id', 'idempotency_key', 'actual_payer__username')


@admin.register(SplitPaymentLedger)
class SplitPaymentLedgerAdmin(admin.ModelAdmin):
    list_display = ('id', 'session', 'entry_type', 'amount', 'payer', 'contribution_slot', 'balance_after', 'created_at')
    list_filter = ('entry_type', 'created_at')
    search_fields = ('reference', 'session__id')
    readonly_fields = ('id', 'session', 'payment', 'entry_type', 'amount', 'payer', 'contribution_slot', 'reference', 'balance_after', 'metadata', 'created_at')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SplitRefund)
class SplitRefundAdmin(admin.ModelAdmin):
    list_display = ('id', 'payment', 'actual_payer', 'amount', 'gateway_refund_id', 'reason', 'status', 'initiated_at', 'completed_at')
    list_filter = ('status', 'reason', 'initiated_at')
    search_fields = ('gateway_refund_id', 'actual_payer__username', 'payment__id')


@admin.register(SplitWebhookEvent)
class SplitWebhookEventAdmin(admin.ModelAdmin):
    list_display = ('id', 'event_id', 'event_type', 'processed_successfully', 'created_at')
    list_filter = ('processed_successfully', 'event_type')
    search_fields = ('event_id',)


@admin.register(RestaurantSettlement)
class RestaurantSettlementAdmin(admin.ModelAdmin):
    list_display = ('id', 'session', 'restaurant_id', 'gross_collected_amount', 'refunded_amount', 'net_settlement_amount', 'settlement_status', 'settlement_reference')
    list_filter = ('settlement_status', 'restaurant_id')
    search_fields = ('settlement_reference', 'session__id')
