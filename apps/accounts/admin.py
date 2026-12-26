from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import CustomUser


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ('Profile Information', {
            'fields': (
                'profile_picture',
                'about',
                'phone',
                'address',
                'city',
                'state',
                'country',
                'zip_code',
                'is_deleted',
                'deleted_at',
            )
        }),
    )
    list_display = ('username', 'email', 'phone', 'is_staff', 'is_deleted')
    search_fields = ('username', 'email', 'phone')
