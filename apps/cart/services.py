from django.utils import timezone
from .models import Cart
from apps.menu.models import MenuItem


def add_or_update_cart_item(user, menu_item: MenuItem, quantity: int):
    """
    Adds a menu item to the user's cart or increments quantity if already present.
    """
    cart_item, created = Cart.objects.get_or_create(
        is_deleted=False,
        user=user,
        menu_item=menu_item,
        defaults={'quantity': quantity}
    )
    if not created:
        cart_item.quantity += quantity
        cart_item.save(update_fields=['quantity'])
    return cart_item, created


def soft_delete_user_cart_item(user, slug: str):
    """
    Soft deletes an item from the user's cart identified by MenuItem slug.
    Returns (success: bool, error_message: str | None).
    """
    menu_item = MenuItem.objects.filter(slug=slug, is_deleted=False).first()
    if not menu_item:
        return False, "Menu item not found or is deleted."

    cart_item = Cart.objects.filter(user=user, menu_item=menu_item, is_deleted=False).first()
    if not cart_item:
        return False, "Cart item not found or already deleted."

    cart_item.is_deleted = True
    cart_item.deleted_at = timezone.now()
    cart_item.save(update_fields=['is_deleted', 'deleted_at'])
    return True, None


def clear_user_cart(user):
    """
    Soft deletes all active cart items for the given user.
    """
    return Cart.objects.filter(user=user, is_deleted=False).update(is_deleted=True)


def get_user_cart_items(user):
    """
    Returns queryset of active cart items for the user.
    """
    return Cart.objects.filter(user=user, is_deleted=False)


def calculate_cart_total(cart_items):
    """
    Computes total cart price across all items.
    """
    return sum(item.quantity * item.menu_item.price for item in cart_items if item.menu_item)
