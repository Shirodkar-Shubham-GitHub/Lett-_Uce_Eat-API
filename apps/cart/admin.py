from django.contrib import admin
from .models import Cart


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'menu_item', 'quantity', 'is_deleted')
    list_filter = ('is_deleted',)
    search_fields = ('user__username', 'menu_item__name')
