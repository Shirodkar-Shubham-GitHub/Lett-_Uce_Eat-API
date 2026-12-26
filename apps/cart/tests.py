from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.cart.models import Cart
from apps.cart.serializers import CartSerializer, DishDetailsPageSerializer
from apps.cart.services import (
    add_or_update_cart_item,
    soft_delete_user_cart_item,
    clear_user_cart,
    get_user_cart_items,
    calculate_cart_total,
)
from apps.menu.models import MenuItem
from common.utils import generate_test_image

User = get_user_model()


def create_menu_item(name="Caesar Salad", price="180.00", is_available=True):
    return MenuItem.objects.create(
        name=name,
        price=Decimal(str(price)),
        image=generate_test_image(),
        cuisine="continental",
        diet_type="veg",
        is_available=is_available,
    )


class CartModelSerializerServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="cartuser", email="cart@example.com", password="StrongPassword123!")
        self.dish = create_menu_item(name="Caesar Salad", price="180.00")
        self.long_dish = create_menu_item(name="One Two Three Four Five Six Words")

    def test_cart_model_total_price_str_and_slug(self):
        cart = Cart.objects.create(user=self.user, menu_item=self.dish, quantity=3)
        self.assertEqual(cart.total_price(), Decimal("540.00"))
        self.assertEqual(str(cart), "Caesar Salad - 3 x 180.00")
        self.assertEqual(cart.slug, "caesar-salad")

        cart_long = Cart.objects.create(user=self.user, menu_item=self.long_dish, quantity=1)
        self.assertTrue(cart_long.slug.startswith("one-two-three-four-five-"))

        cart_no_item = Cart.objects.create(user=self.user, menu_item=None, quantity=2)
        self.assertEqual(cart_no_item.total_price(), 0)
        self.assertIn("Cart item", str(cart_no_item))

    def test_cart_serializers(self):
        cart = Cart.objects.create(user=self.user, menu_item=self.dish, quantity=2)
        self.assertEqual(set(CartSerializer(cart).data.keys()), {"id", "menu_item", "quantity"})
        detail = DishDetailsPageSerializer(cart).data
        self.assertEqual(set(detail.keys()), {"id", "user", "menu_item", "total_price", "quantity"})
        self.assertEqual(detail["total_price"], Decimal("360.00"))

    def test_cart_services(self):
        item, created = add_or_update_cart_item(self.user, self.dish, 2)
        self.assertTrue(created)
        self.assertEqual(item.quantity, 2)

        item2, created2 = add_or_update_cart_item(self.user, self.dish, 3)
        self.assertFalse(created2)
        self.assertEqual(item2.quantity, 5)

        items = get_user_cart_items(self.user)
        self.assertEqual(items.count(), 1)
        self.assertEqual(calculate_cart_total(items), Decimal("900.00"))

        ok, err = soft_delete_user_cart_item(self.user, self.dish.slug)
        self.assertTrue(ok)
        self.assertIsNone(err)

        ok2, err2 = soft_delete_user_cart_item(self.user, self.dish.slug)
        self.assertFalse(ok2)
        self.assertIn("not found", err2)

        add_or_update_cart_item(self.user, self.long_dish, 1)
        clear_user_cart(self.user)
        self.assertEqual(get_user_cart_items(self.user).count(), 0)


class CartAPITests(TestCase):
    def setUp(self):
        self.anon_client = APIClient()
        self.user = User.objects.create_user(username="cartapi", email="cartapi@example.com", password="StrongPassword123!")
        self.client = APIClient()
        refresh = RefreshToken.for_user(self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")

        self.dish = create_menu_item(name="Greek Bowl", price="220.00")
        self.unavailable = create_menu_item(name="Sold Out Bowl", price="200.00", is_available=False)

    def test_cart_endpoints_require_authentication(self):
        self.assertEqual(self.anon_client.get("/api/cart/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.anon_client.post(f"/api/dish_details/{self.dish.slug}/add_to_cart/", {"quantity": 1}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(self.anon_client.put(f"/api/cart/delete/{self.dish.slug}/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.anon_client.post("/api/cart/clear/").status_code, status.HTTP_401_UNAUTHORIZED)

    def test_add_to_cart_get_delete_and_clear_flow(self):
        empty_resp = self.client.get("/api/cart/")
        self.assertFalse(empty_resp.data["success"])
        self.assertEqual(empty_resp.data["status"], status.HTTP_404_NOT_FOUND)

        bad_qty = self.client.post(
            f"/api/dish_details/{self.dish.slug}/add_to_cart/",
            {"quantity": 0},
            format="json",
        )
        self.assertFalse(bad_qty.data["success"])
        self.assertEqual(bad_qty.data["status"], status.HTTP_400_BAD_REQUEST)

        unavail_resp = self.client.post(
            f"/api/dish_details/{self.unavailable.slug}/add_to_cart/",
            {"quantity": 1},
            format="json",
        )
        self.assertFalse(unavail_resp.data["success"])
        self.assertEqual(unavail_resp.data["status"], status.HTTP_404_NOT_FOUND)

        add_resp = self.client.post(
            f"/api/dish_details/{self.dish.slug}/add_to_cart/",
            {"quantity": 2},
            format="json",
        )
        self.assertEqual(add_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(add_resp.data["data"]["quantity"], 2)

        inc_resp = self.client.post(
            f"/api/dish_details/{self.dish.slug}/add_to_cart/",
            {"quantity": 1},
            format="json",
        )
        self.assertEqual(inc_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(inc_resp.data["data"]["quantity"], 3)

        get_resp = self.client.get("/api/cart/")
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(get_resp.data["total_cart_price"], Decimal("660.00"))

        del_resp = self.client.put(f"/api/cart/delete/{self.dish.slug}/")
        self.assertTrue(del_resp.data["success"])

        self.client.post(f"/api/dish_details/{self.dish.slug}/add_to_cart/", {"quantity": 1}, format="json")
        clear_resp = self.client.post("/api/cart/clear/")
        self.assertTrue(clear_resp.data["success"])
        self.assertEqual(Cart.objects.filter(user=self.user, is_deleted=False).count(), 0)

