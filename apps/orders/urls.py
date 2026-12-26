from django.urls import path
from .views import (
    CreateOrderAPI,
    ConfirmOrderPaymentAPI,
    ActiveOrderListAPI,
    PastOrderListAPI,
)

urlpatterns = [
    path('order/create/', CreateOrderAPI.as_view(), name='order-create'),
    path('order/confirm/', ConfirmOrderPaymentAPI.as_view(), name='order-confirm'),
    path('order/', ActiveOrderListAPI.as_view(), name='order-detail'),
    path('past_order/', PastOrderListAPI.as_view(), name='past-order-detail'),
]
