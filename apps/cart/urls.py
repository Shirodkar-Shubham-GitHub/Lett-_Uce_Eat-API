from django.urls import path
from .views import (
    DishDetailsCreateAPI,
    CartListAPI,
    CartItemDeleteAPI,
    CartClearAPI,
)

urlpatterns = [
    path('dish_details/<slug:slug>/add_to_cart/', DishDetailsCreateAPI.as_view(), name='dish-item-add-to-cart'),
    path('cart/', CartListAPI.as_view(), name='cart_items-detail'),
    path('cart/delete/<slug:slug>/', CartItemDeleteAPI.as_view(), name='cart-items-delete'),
    path('cart/clear/', CartClearAPI.as_view(), name='cart-clear'),
]
