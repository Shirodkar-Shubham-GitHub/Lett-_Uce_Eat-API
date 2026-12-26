from django.contrib import admin
from .models import Order, PastOrder


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'dish', 'quantity', 'total_price', 'status', 'created_at')
    list_filter = ('status', 'is_deleted')
    search_fields = ('user__username', 'dish__name', 'razorpay_order_id', 'razorpay_payment_id')


@admin.register(PastOrder)
class PastOrderAdmin(admin.ModelAdmin):
    list_display = ('id', 'order', 'status', 'delivery_date')
    list_filter = ('status',)
