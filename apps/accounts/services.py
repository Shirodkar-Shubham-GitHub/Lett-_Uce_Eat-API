import requests
from django.conf import settings
from django.core.mail import EmailMessage
from rest_framework_simplejwt.tokens import RefreshToken
from .models import CustomUser


def send_registration_notifications(new_user: CustomUser):
    """
    Sends registration confirmation email to user and notification email to admin.
    """
    subject_user = 'Welcome to Lett\' uce Eat!'
    message_user = f"""
    Dear {new_user.username},

    Welcome to Lett' uce Eat! We are thrilled to have you join our platform.

    ------------------------------------------------------------
    Account Details:
    Username: {new_user.username}
    Email: {new_user.email}
    ------------------------------------------------------------

    Please complete your profile to enjoy seamless food ordering.

    Best regards,
    Lett' uce Eat Team
    """
    EmailMessage(
        subject_user,
        message_user,
        settings.EMAIL_HOST_USER,
        [new_user.email]
    ).send(fail_silently=True)

    admin_email = getattr(settings, 'ADMIN_EMAIL', '')
    if admin_email:
        subject_admin = f'New User Registration: {new_user.username}'
        message_admin = f"""
        Dear Admin,

        A new user has registered on the Lett' uce Eat platform.

        User: {new_user.username}
        Email: {new_user.email}

        Lett' uce Eat Notification System
        """
        EmailMessage(
            subject_admin,
            message_admin,
            settings.EMAIL_HOST_USER,
            [admin_email]
        ).send(fail_silently=True)


def verify_google_token(token: str):
    """
    Verifies a Google ID token with Google's OAuth2 API.
    """
    try:
        response = requests.get(
            f"https://oauth2.googleapis.com/tokeninfo?id_token={token}",
            timeout=10
        )
        if response.status_code == 200:
            return response.json()
    except Exception:
        pass
    return None


def get_or_create_google_user(data: dict):
    """
    Finds or creates a CustomUser given verified Google token payload.
    """
    email = data.get("email")
    if not email:
        return None, False

    name = data.get("name", "")
    first_name, last_name = (
        name.split(" ", 1) if " " in name else (name, "")
    )

    user, created = CustomUser.objects.get_or_create(
        email=email,
        defaults={
            "username": email.split("@")[0],
            "first_name": first_name,
            "last_name": last_name,
        },
    )
    return user, created


def send_google_auth_notifications(user, created: bool):
    """
    Sends email notifications upon Google authentication.
    """
    if created:
        admin_email = getattr(settings, "ADMIN_EMAIL", "")
        if admin_email:
            subject_admin = f"New User Logged In via Google: {user.username}"
            message_admin = f"""
            Dear Admin,

            A new user has logged in to the Lett' uce Eat platform via Google.

            User Name: {user.username}
            Email: {user.email}

            Lett' uce Eat System Notification
            """
            EmailMessage(
                subject_admin,
                message_admin,
                settings.EMAIL_HOST_USER,
                [admin_email]
            ).send(fail_silently=True)

    subject_user = "Login Successful - Complete Your Profile"
    message_user = f"""
    Dear {user.username},

    Congratulations! You have successfully logged in to the Lett' uce Eat platform using your Google account.
    Please ensure your profile and delivery addresses are up to date.

    Best regards,
    Lett' uce Eat Team
    """
    EmailMessage(
        subject_user,
        message_user,
        settings.EMAIL_HOST_USER,
        [user.email]
    ).send(fail_silently=True)


def generate_tokens_for_user(user):
    """
    Generates refresh and access JWT tokens for a user.
    """
    refresh = RefreshToken.for_user(user)
    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }
