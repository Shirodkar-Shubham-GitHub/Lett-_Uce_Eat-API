from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from .views import RegisterAPI, GoogleAuthView

urlpatterns = [
    path('token/', TokenObtainPairView.as_view(), name='access-token'),
    path('token/refresh/', TokenRefreshView.as_view(), name='refresh-token'),
    path('register/', RegisterAPI.as_view(), name='user-register'),
    path('auth/google/', GoogleAuthView.as_view(), name='google_auth'),
]
