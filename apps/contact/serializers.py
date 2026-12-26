from rest_framework import serializers
from .models import Contact


class ContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contact
        fields = ['id', 'name', 'email', 'message']

    def validate(self, validated_data):
        if not getattr(self, 'partial', False):
            if not validated_data.get('name'):
                raise serializers.ValidationError('Name field is required')
            if not validated_data.get('email'):
                raise serializers.ValidationError('Email field is required')
            if not validated_data.get('message'):
                raise serializers.ValidationError('Message field is required')
        else:
            if 'name' in validated_data and not validated_data.get('name'):
                raise serializers.ValidationError('Name cannot be empty')
            if 'email' in validated_data and not validated_data.get('email'):
                raise serializers.ValidationError('Email cannot be empty')
            if 'message' in validated_data and not validated_data.get('message'):
                raise serializers.ValidationError('Message cannot be empty')
        return validated_data
