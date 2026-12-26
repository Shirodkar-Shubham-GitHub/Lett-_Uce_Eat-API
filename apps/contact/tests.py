from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.contact.models import Contact
from apps.contact.serializers import ContactSerializer

User = get_user_model()


class ContactModelAndSerializerTests(TestCase):
    def test_contact_model_and_serializer_validation(self):
        contact = Contact.objects.create(
            name="Aarav",
            email="aarav@example.com",
            message="Is the salad gluten-free?",
        )
        self.assertEqual(str(contact), "Aarav")

        bad = ContactSerializer(data={"name": "Aarav", "email": "aarav@example.com"})
        self.assertFalse(bad.is_valid())

        partial_ok = ContactSerializer(contact, data={"message": "Updated message"}, partial=True)
        self.assertTrue(partial_ok.is_valid(), partial_ok.errors)

        partial_empty = ContactSerializer(contact, data={"message": ""}, partial=True)
        self.assertFalse(partial_empty.is_valid())


class ContactAPITests(TestCase):
    def setUp(self):
        self.anon = APIClient()
        self.user = User.objects.create_user(
            username="contactadmin",
            email="contactadmin@example.com",
            password="StrongPassword123!",
        )
        self.auth_client = APIClient()
        refresh = RefreshToken.for_user(self.user)
        self.auth_client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")

    def test_contact_list_requires_auth_and_handles_empty(self):
        self.assertEqual(self.anon.get("/api/contact/").status_code, status.HTTP_401_UNAUTHORIZED)

        empty_resp = self.auth_client.get("/api/contact/")
        self.assertFalse(empty_resp.data["success"])
        self.assertEqual(empty_resp.data["status"], status.HTTP_404_NOT_FOUND)

    def test_contact_create_list_update_delete_apis(self):
        bad_create = self.anon.post("/api/contact/create/", {"name": "Only Name"}, format="json")
        self.assertFalse(bad_create.data["success"])
        self.assertEqual(bad_create.data["status"], status.HTTP_400_BAD_REQUEST)

        ok_create = self.anon.post(
            "/api/contact/create/",
            {"name": "Riya", "email": "riya@example.com", "message": "Cancel order #12 please"},
            format="json",
        )
        self.assertEqual(ok_create.status_code, status.HTTP_201_CREATED)
        self.assertTrue(ok_create.data["success"])

        contact = Contact.objects.get(email="riya@example.com")

        list_resp = self.auth_client.get("/api/contact/")
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(list_resp.data["data"]["count"], 1)

        upd_resp = self.anon.put(
            f"/api/contact/update/{contact.id}/",
            {"message": "Resolved via support"},
            format="json",
        )
        self.assertTrue(upd_resp.data["success"])
        self.assertEqual(upd_resp.data["data"]["message"], "Resolved via support")

        upd_404 = self.anon.put("/api/contact/update/99999/", {"message": "x"}, format="json")
        self.assertFalse(upd_404.data["success"])
        self.assertEqual(upd_404.data["status"], status.HTTP_404_NOT_FOUND)

        del_resp = self.anon.put(f"/api/contact/delete/{contact.id}/")
        self.assertTrue(del_resp.data["success"])
        contact.refresh_from_db()
        self.assertTrue(contact.is_deleted)

        del_404 = self.anon.put("/api/contact/delete/99999/")
        self.assertFalse(del_404.data["success"])
        self.assertEqual(del_404.data["status"], status.HTTP_404_NOT_FOUND)

