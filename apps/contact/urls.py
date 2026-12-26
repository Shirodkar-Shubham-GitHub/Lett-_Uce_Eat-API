from django.urls import path
from .views import (
    ContactListAPI,
    ContactCreateAPI,
    ContactUpdateAPI,
    ContactDeleteAPI,
)

urlpatterns = [
    path('contact/', ContactListAPI.as_view(), name='contact-detail'),
    path('contact/create/', ContactCreateAPI.as_view(), name='contact-create'),
    path('contact/update/<int:pk>/', ContactUpdateAPI.as_view(), name='contact-update'),
    path('contact/delete/<int:pk>/', ContactDeleteAPI.as_view(), name='contact-delete'),
]
