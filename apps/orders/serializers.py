from rest_framework import serializers
from .models import Order


class OrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = [
            'id',
            'user',
            'dish',
            'quantity',
            'total_price',
            'calculate_total_price',
            'status',
            'created_at',
            'razorpay_order_id',
        ]

    def create(self, validated_data):
        cart_items = validated_data.get('cart_items', [])
        orders = []
        for cart_item in cart_items:
            order = Order.objects.create(
                user=validated_data['user'],
                dish=cart_item.menu_item,
                quantity=cart_item.quantity,
                total_price=cart_item.total_price(),
            )
            orders.append(order)
        return orders

    def validate(self, validated_data):
        if 'status' in validated_data and not validated_data.get('status'):
            raise serializers.ValidationError('Status field is required')
        return validated_data


class PastOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = [
            'id',
            'dish',
            'quantity',
            'total_price',
            'calculate_total_price',
            'status',
            'updated_at',
        ]

    def validate(self, validated_data):
        if 'status' in validated_data and not validated_data.get('status'):
            raise serializers.ValidationError('Status field is required')
        return validated_data
