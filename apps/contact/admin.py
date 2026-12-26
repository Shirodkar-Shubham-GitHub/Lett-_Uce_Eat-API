from django.contrib import admin
from .models import Contact


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'email', 'created_at', 'is_deleted')
    list_filter = ('is_deleted',)
    search_fields = ('name', 'email')
