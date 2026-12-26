from django.contrib import admin
from .models import MenuItem, Badge


@admin.register(Badge)
class BadgeAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'description')
    search_fields = ('name',)


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'price', 'is_available', 'cuisine', 'diet_type', 'is_deleted')
    list_filter = ('is_available', 'cuisine', 'diet_type', 'is_deleted')
    search_fields = ('name', 'slug')
    prepopulated_fields = {'slug': ('name',)}
