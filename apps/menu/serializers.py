from rest_framework import serializers
from .models import MenuItem, Badge


class HeroPageSerializer(serializers.ModelSerializer):
    class Meta:
        model = MenuItem
        fields = ['id', 'image', 'name', 'price', 'slug']


class DishDetailsSerializer(serializers.ModelSerializer):
    badges = serializers.PrimaryKeyRelatedField(
        many=True,
        read_only=True
    )

    class Meta:
        model = MenuItem
        fields = [
            'id',
            'image',
            'name',
            'price',
            'is_available',
            'cuisine',
            'diet_type',
            'badges',
            'slug',
        ]


class MenuItemSerializer(serializers.ModelSerializer):
    badges = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Badge.objects.all(),
        required=False
    )

    class Meta:
        model = MenuItem
        fields = [
            'id',
            'image',
            'name',
            'price',
            'is_available',
            'cuisine',
            'diet_type',
            'badges',
            'slug',
        ]
