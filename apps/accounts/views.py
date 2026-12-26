from django.db import transaction
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RegisterSerializer, GoogleAuthSerializer, UserProfileSerializer
from .services import (
    send_registration_notifications,
    verify_google_token,
    get_or_create_google_user,
    send_google_auth_notifications,
    generate_tokens_for_user,
)


class RegisterAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def post(self, request):
        data = {
            "username": request.data.get("username"),
            "email": request.data.get("email"),
            "password": request.data.get("password"),
        }

        serializer = RegisterSerializer(data=data)
        if serializer.is_valid():
            try:
                serializer.save()
                new_user = serializer.instance
                send_registration_notifications(new_user)

                return Response({
                    "success": True,
                    "message": "User created successfully. Please check your email to complete your profile (user) and notify admin (admin)."
                }, status=status.HTTP_201_CREATED)
            except Exception as e:
                return Response({
                    "success": False,
                    "message": f"An error occurred: {str(e)}"
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        else:
            return Response({
                "success": False,
                "message": "Invalid data",
                "errors": serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)


class GoogleAuthView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        """
        Expects: { "token": "GOOGLE_ID_TOKEN" }
        """
        serializer = GoogleAuthSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({"error": "Token is required"}, status=status.HTTP_400_BAD_REQUEST)

        token = serializer.validated_data["token"]
        token_data = verify_google_token(token)
        if not token_data:
            return Response({"error": "Invalid Google token"}, status=status.HTTP_400_BAD_REQUEST)

        user, created = get_or_create_google_user(token_data)
        if not user:
            return Response({"error": "Email not provided"}, status=status.HTTP_400_BAD_REQUEST)

        send_google_auth_notifications(user, created)
        tokens = generate_tokens_for_user(user)

        return Response(
            {
                "refresh": tokens["refresh"],
                "access": tokens["access"],
                "user": UserProfileSerializer(user).data,
            },
            status=status.HTTP_200_OK
        )
