from django.urls import path
from .views import (
    HeroPageListAPI,
    MenuCardListAPI,
    DishDetailsAPI,
    MenuItemListAPI,
    MenuItemCreateAPI,
    MenuItemUpdateAPI,
    MenuItemDeleteAPI,
)

urlpatterns = [
    path('hero_page/', HeroPageListAPI.as_view(), name='hero-page-detail'),
    path('menu_card/', MenuCardListAPI.as_view(), name='menu-card-detail'),
    path('dish_details/<slug:slug>/', DishDetailsAPI.as_view(), name='dish-details'),
    path('menu_item/', MenuItemListAPI.as_view(), name='menu_item-detail'),
    path('menu_item/create/', MenuItemCreateAPI.as_view(), name='menu_item-create'),
    path('menu_item/update/<int:pk>/', MenuItemUpdateAPI.as_view(), name='menu_item-update'),
    path('menu_item/update/<slug:slug>/', MenuItemUpdateAPI.as_view(), name='menu_item-update-slug'),
    path('menu_item/delete/<int:pk>/', MenuItemDeleteAPI.as_view(), name='menu_item-delete'),
    path('menu_item/delete/<slug:slug>/', MenuItemDeleteAPI.as_view(), name='menu_item-delete-slug'),
]
