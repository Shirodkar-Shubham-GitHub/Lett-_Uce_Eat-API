from django.urls import path
from .views import (
    # Session
    CreateSplitBillSessionAPI,
    RetrieveSplitBillSessionAPI,
    UpdateDraftAllocationsAPI,
    LockSessionAPI,
    CancelSessionAPI,
    SessionProgressAPI,
    # Participants & QR
    GenerateInvitationAPI,
    JoinSessionAPI,
    ContributionListAPI,
    ResolveQRTokenAPI,
    # Reservation
    RequestReservationAPI,
    ReservationStatusAPI,
    ReleaseReservationAPI,
    # Payment & Webhook
    InitiatePaymentAPI,
    ConfirmPaymentAPI,
    PaymentStatusAPI,
    RazorpayWebhookAPI,
    PaymentHistoryAPI,
    # Order Finalization
    FinalizationStatusAPI,
    AssociatedOrdersAPI,
    # Refunds & Settlement
    RefundStatusAPI,
    RefundHistoryAPI,
    SettlementStatusAPI,
)

urlpatterns = [
    # Session Management
    path('session/create/', CreateSplitBillSessionAPI.as_view(), name='split-session-create'),
    path('session/<uuid:session_id>/', RetrieveSplitBillSessionAPI.as_view(), name='split-session-detail'),
    path('session/<uuid:session_id>/allocations/', UpdateDraftAllocationsAPI.as_view(), name='split-session-allocations'),
    path('session/<uuid:session_id>/lock/', LockSessionAPI.as_view(), name='split-session-lock'),
    path('session/<uuid:session_id>/cancel/', CancelSessionAPI.as_view(), name='split-session-cancel'),
    path('session/<uuid:session_id>/progress/', SessionProgressAPI.as_view(), name='split-session-progress'),

    # Participants & QR Resolution
    path('session/<uuid:session_id>/invite/', GenerateInvitationAPI.as_view(), name='split-session-invite'),
    path('invitation/join/', JoinSessionAPI.as_view(), name='split-session-join'),
    path('session/<uuid:session_id>/contributions/', ContributionListAPI.as_view(), name='split-session-contributions'),
    path('qr/<str:qr_token>/', ResolveQRTokenAPI.as_view(), name='split-session-qr-resolve'),

    # Restaurant Reservation
    path('session/<uuid:session_id>/reserve/', RequestReservationAPI.as_view(), name='split-session-reserve'),
    path('session/<uuid:session_id>/reservation/', ReservationStatusAPI.as_view(), name='split-session-reservation-status'),
    path('session/<uuid:session_id>/reservation/release/', ReleaseReservationAPI.as_view(), name='split-session-reservation-release'),

    # Payments & Webhook
    path('payment/initiate/', InitiatePaymentAPI.as_view(), name='split-payment-initiate'),
    path('payment/confirm/', ConfirmPaymentAPI.as_view(), name='split-payment-confirm'),
    path('payment/<uuid:payment_id>/status/', PaymentStatusAPI.as_view(), name='split-payment-status'),
    path('webhook/razorpay/', RazorpayWebhookAPI.as_view(), name='split-razorpay-webhook'),
    path('session/<uuid:session_id>/history/', PaymentHistoryAPI.as_view(), name='split-payment-history'),

    # Order Finalization
    path('session/<uuid:session_id>/finalization/', FinalizationStatusAPI.as_view(), name='split-finalization-status'),
    path('session/<uuid:session_id>/orders/', AssociatedOrdersAPI.as_view(), name='split-session-orders'),

    # Refunds & Settlement
    path('refund/<uuid:refund_id>/status/', RefundStatusAPI.as_view(), name='split-refund-status'),
    path('session/<uuid:session_id>/refunds/', RefundHistoryAPI.as_view(), name='split-session-refunds'),
    path('session/<uuid:session_id>/settlement/', SettlementStatusAPI.as_view(), name='split-session-settlement'),
]
