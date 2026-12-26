from decimal import Decimal
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIRequestFactory

from apps.cart.models import Cart
from apps.menu.models import MenuItem
from apps.split_bill.services import create_split_session
from common.exceptions import (
    ApplicationError,
    ValidationError,
    NotFoundError,
    ConflictError,
    PermissionDeniedError,
    PaymentError,
    BusinessRuleViolation,
)
from common.pagination import StandardLimitOffsetPagination
from common.permissions import IsOwnerOrAdmin, IsSessionHost, IsSessionParticipantOrHost
from common.responses import api_response
from common.utils import generate_test_image
from common.validators import PHONE_REGEX_VALIDATOR

User = get_user_model()


class CommonUtilitiesTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()

    def test_custom_exceptions_status_codes(self):
        self.assertEqual(ApplicationError(status_code=418).status_code, 418)
        self.assertEqual(ValidationError().status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(NotFoundError().status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(ConflictError().status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(PermissionDeniedError().status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(PaymentError().status_code, status.HTTP_402_PAYMENT_REQUIRED)
        self.assertEqual(BusinessRuleViolation().status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)

    def test_pagination_defaults(self):
        paginator = StandardLimitOffsetPagination()
        self.assertEqual(paginator.default_limit, 10)
        self.assertEqual(paginator.max_limit, 100)

    def test_api_response_helper(self):
        resp = api_response(
            success=True,
            message="Done",
            data={"id": 1},
            errors=None,
            status_code=status.HTTP_201_CREATED,
            extra={"meta": "ok"},
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["data"], {"id": 1})
        self.assertEqual(resp.data["meta"], "ok")

    def test_generate_test_image_and_phone_validator(self):
        img = generate_test_image("sample.jpg")
        self.assertEqual(img.content_type, "image/jpeg")
        self.assertGreater(img.size, 0)

        PHONE_REGEX_VALIDATOR("+919876543210")
        with self.assertRaises(DjangoValidationError):
            PHONE_REGEX_VALIDATOR("abc-123")

    def test_permissions(self):
        owner = User.objects.create_user(username="owner", email="owner@example.com", password="StrongPassword123!")
        other = User.objects.create_user(username="other", email="other@example.com", password="StrongPassword123!")
        staff = User.objects.create_user(
            username="staffuser",
            email="staff@example.com",
            password="StrongPassword123!",
            is_staff=True,
        )

        obj = SimpleNamespace(user=owner)
        perm_owner = IsOwnerOrAdmin()

        req_owner = self.factory.get("/")
        req_owner.user = owner
        self.assertTrue(perm_owner.has_object_permission(req_owner, None, obj))

        req_other = self.factory.get("/")
        req_other.user = other
        self.assertFalse(perm_owner.has_object_permission(req_other, None, obj))

        req_staff = self.factory.get("/")
        req_staff.user = staff
        self.assertTrue(perm_owner.has_object_permission(req_staff, None, obj))

        dish = MenuItem.objects.create(
            name="Perm Dish",
            price=Decimal("200.00"),
            image=generate_test_image(),
            cuisine="continental",
            diet_type="veg",
        )
        Cart.objects.create(user=owner, menu_item=dish, quantity=1)
        session = create_split_session(host=owner, participant_count=2)

        host_perm = IsSessionHost()
        part_perm = IsSessionParticipantOrHost()
        self.assertTrue(host_perm.has_object_permission(req_owner, None, session))
        self.assertFalse(host_perm.has_object_permission(req_other, None, session))
        self.assertTrue(part_perm.has_object_permission(req_owner, None, session))
        self.assertFalse(part_perm.has_object_permission(req_other, None, session))

