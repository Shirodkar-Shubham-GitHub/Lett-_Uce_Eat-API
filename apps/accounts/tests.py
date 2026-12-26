from unittest.mock import patch, MagicMock
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import CustomUser, States
from apps.accounts.serializers import RegisterSerializer, GoogleAuthSerializer, UserProfileSerializer
from apps.accounts.services import (
    send_registration_notifications,
    verify_google_token,
    get_or_create_google_user,
    send_google_auth_notifications,
    generate_tokens_for_user,
)


def create_user(username="testuser", email="testuser@example.com", password="StrongPassword123!", **extra):
    return CustomUser.objects.create_user(
        username=username,
        email=email,
        password=password,
        **extra,
    )


class AccountsModelTests(TestCase):
    def test_custom_user_creation_and_str(self):
        user = create_user(
            username="alice",
            email="alice@example.com",
            phone="+919876543210",
            city="Mumbai",
            state=States.MAHARASHTRA,
        )
        self.assertEqual(str(user), "alice")
        self.assertEqual(user.state, "maharashtra")
        self.assertFalse(user.is_deleted)

    def test_custom_user_phone_validator(self):
        user = CustomUser(username="badphone", email="bad@example.com", phone="invalid-phone")
        user.set_password("StrongPass123!")
        with self.assertRaises(ValidationError):
            user.full_clean()


class AccountsSerializerTests(TestCase):
    def test_register_serializer_valid_creates_hashed_user(self):
        serializer = RegisterSerializer(data={
            "username": "bob",
            "email": "bob@example.com",
            "password": "ComplexPassword123!",
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)
        user = serializer.save()
        self.assertTrue(user.check_password("ComplexPassword123!"))
        self.assertEqual(user.email, "bob@example.com")

    def test_register_serializer_duplicate_email_fails(self):
        create_user(username="existing", email="dup@example.com")
        serializer = RegisterSerializer(data={
            "username": "another",
            "email": "dup@example.com",
            "password": "ComplexPassword123!",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("email", serializer.errors)

    def test_register_serializer_weak_password_fails(self):
        serializer = RegisterSerializer(data={
            "username": "weakuser",
            "email": "weak@example.com",
            "password": "123",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("password", serializer.errors)

    def test_google_auth_serializer(self):
        self.assertTrue(GoogleAuthSerializer(data={"token": "abc"}).is_valid())
        self.assertFalse(GoogleAuthSerializer(data={}).is_valid())

    def test_user_profile_serializer_fields(self):
        user = create_user(username="prof", email="prof@example.com", first_name="Jane", last_name="Doe")
        data = UserProfileSerializer(user).data
        self.assertEqual(set(data.keys()), {"id", "email", "username", "first_name", "last_name"})
        self.assertEqual(data["first_name"], "Jane")


class AccountsServiceTests(TestCase):
    @override_settings(EMAIL_HOST_USER="noreply@lettuceeat.com", ADMIN_EMAIL="admin@lettuceeat.com")
    def test_send_registration_notifications_sends_user_and_admin_emails(self):
        user = create_user(username="notified", email="notified@example.com")
        send_registration_notifications(user)
        self.assertEqual(len(mail.outbox), 2)
        recipients = [m.to[0] for m in mail.outbox]
        self.assertIn("notified@example.com", recipients)
        self.assertIn("admin@lettuceeat.com", recipients)

    @patch("apps.accounts.services.requests.get")
    def test_verify_google_token_success_and_failure(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"email": "g@example.com", "name": "Google User"}
        mock_get.return_value = mock_resp

        result = verify_google_token("valid-token")
        self.assertEqual(result["email"], "g@example.com")

        mock_resp.status_code = 400
        self.assertIsNone(verify_google_token("bad-token"))

        mock_get.side_effect = Exception("network error")
        self.assertIsNone(verify_google_token("timeout-token"))

    def test_get_or_create_google_user(self):
        user, created = get_or_create_google_user({"email": "guser@example.com", "name": "First Last"})
        self.assertTrue(created)
        self.assertEqual(user.username, "guser")
        self.assertEqual(user.first_name, "First")
        self.assertEqual(user.last_name, "Last")

        user2, created2 = get_or_create_google_user({"email": "guser@example.com", "name": "First Last"})
        self.assertFalse(created2)
        self.assertEqual(user.id, user2.id)

        no_user, created3 = get_or_create_google_user({"name": "No Email"})
        self.assertIsNone(no_user)
        self.assertFalse(created3)

    @override_settings(EMAIL_HOST_USER="noreply@lettuceeat.com", ADMIN_EMAIL="admin@lettuceeat.com")
    def test_send_google_auth_notifications(self):
        user = create_user(username="gnotif", email="gnotif@example.com")
        send_google_auth_notifications(user, created=True)
        self.assertEqual(len(mail.outbox), 2)

        mail.outbox.clear()
        send_google_auth_notifications(user, created=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["gnotif@example.com"])

    def test_generate_tokens_for_user(self):
        user = create_user(username="tokuser", email="tok@example.com")
        tokens = generate_tokens_for_user(user)
        self.assertIn("access", tokens)
        self.assertIn("refresh", tokens)


class AccountsAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = create_user(username="apiuser", email="apiuser@example.com", password="StrongPassword123!")

    @override_settings(EMAIL_HOST_USER="noreply@lettuceeat.com", ADMIN_EMAIL="admin@lettuceeat.com")
    def test_register_api_success_and_validation_errors(self):
        resp = self.client.post(
            "/api/register/",
            {"username": "freshuser", "email": "fresh@example.com", "password": "ComplexPassword123!"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp.data["success"])
        self.assertTrue(CustomUser.objects.filter(username="freshuser").exists())
        self.assertEqual(len(mail.outbox), 2)

        # Invalid registration (missing password & duplicate email)
        bad_resp = self.client.post(
            "/api/register/",
            {"username": "another", "email": "fresh@example.com", "password": "123"},
            format="json",
        )
        self.assertEqual(bad_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(bad_resp.data["success"])
        self.assertIn("errors", bad_resp.data)

    def test_token_obtain_and_refresh_api(self):
        resp = self.client.post(
            "/api/token/",
            {"username": "apiuser", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", resp.data)
        self.assertIn("refresh", resp.data)

        refresh_resp = self.client.post(
            "/api/token/refresh/",
            {"refresh": resp.data["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_resp.data)

    def test_token_obtain_invalid_credentials_and_invalid_refresh(self):
        resp = self.client.post(
            "/api/token/",
            {"username": "apiuser", "password": "WrongPassword!"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

        bad_refresh = self.client.post(
            "/api/token/refresh/",
            {"refresh": "not-a-valid-jwt"},
            format="json",
        )
        self.assertEqual(bad_refresh.status_code, status.HTTP_401_UNAUTHORIZED)

    @patch("apps.accounts.views.verify_google_token")
    @override_settings(EMAIL_HOST_USER="noreply@lettuceeat.com", ADMIN_EMAIL="admin@lettuceeat.com")
    def test_google_auth_api(self, mock_verify):
        # Missing token
        resp_missing = self.client.post("/api/auth/google/", {}, format="json")
        self.assertEqual(resp_missing.status_code, status.HTTP_400_BAD_REQUEST)

        # Invalid Google token
        mock_verify.return_value = None
        resp_invalid = self.client.post("/api/auth/google/", {"token": "bad"}, format="json")
        self.assertEqual(resp_invalid.status_code, status.HTTP_400_BAD_REQUEST)

        # Missing email in Google payload
        mock_verify.return_value = {"name": "No Email"}
        resp_no_email = self.client.post("/api/auth/google/", {"token": "no-email"}, format="json")
        self.assertEqual(resp_no_email.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid Google login
        mock_verify.return_value = {"email": "oauth@example.com", "name": "OAuth Tester"}
        resp_ok = self.client.post("/api/auth/google/", {"token": "good-token"}, format="json")
        self.assertEqual(resp_ok.status_code, status.HTTP_200_OK)
        self.assertIn("access", resp_ok.data)
        self.assertIn("refresh", resp_ok.data)
        self.assertEqual(resp_ok.data["user"]["email"], "oauth@example.com")

