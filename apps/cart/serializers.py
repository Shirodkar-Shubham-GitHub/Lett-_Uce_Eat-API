from rest_framework import serializers
from .models import Cart
from apps.menu.serializers import HeroPageSerializer


class CartSerializer(serializers.ModelSerializer):
    menu_item = HeroPageSerializer(read_only=True)

    class Meta:
        model = Cart
        fields = ['id', 'menu_item', 'quantity']


class DishDetailsPageSerializer(serializers.ModelSerializer):
    menu_item = HeroPageSerializer(read_only=True)

    class Meta:
        model = Cart
        fields = ['id', 'user', 'menu_item', 'total_price', 'quantity']
