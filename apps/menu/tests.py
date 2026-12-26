from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.menu.models import Badge, MenuItem, Cuisines, DietType
from apps.menu.serializers import HeroPageSerializer, DishDetailsSerializer, MenuItemSerializer
from apps.menu.services import (
    soft_delete_menu_item,
    get_hero_page_items,
    get_cuisines_list,
    get_filtered_menu_items,
    get_dish_details_by_slug,
    get_menu_item_by_identifier,
)
from common.utils import generate_test_image

User = get_user_model()


def create_menu_item(
    name="Classic Veggie Salad",
    price="180.00",
    cuisine="continental",
    diet_type="veg",
    is_available=True,
    is_deleted=False,
):
    return MenuItem.objects.create(
        name=name,
        price=Decimal(str(price)),
        image=generate_test_image(),
        cuisine=cuisine,
        diet_type=diet_type,
        is_available=is_available,
        is_deleted=is_deleted,
    )


class MenuModelTests(TestCase):
    def test_badge_creation_and_str(self):
        badge = Badge.objects.create(name="Chef Special", description="Recommended by chef")
        self.assertEqual(str(badge), "Chef Special")

    def test_menuitem_slug_generation_short_and_long_and_duplicate(self):
        item1 = create_menu_item(name="Margherita Pizza")
        self.assertEqual(item1.slug, "margherita-pizza")

        item2 = create_menu_item(name="Margherita Pizza")
        self.assertEqual(item2.slug, "margherita-pizza-1")

        long_item = create_menu_item(name="Super Fresh Organic Avocado Quinoa Power Bowl")
        self.assertTrue(long_item.slug.startswith("super-fresh-organic-avocado-quinoa-"))
        self.assertEqual(str(long_item), "Super Fresh Organic Avocado Quinoa Power Bowl")


class MenuSerializerTests(TestCase):
    def test_menu_serializers(self):
        badge = Badge.objects.create(name="Organic")
        item = create_menu_item(name="Garden Salad", price="210.00", cuisine=Cuisines.ITALIAN, diet_type=DietType.VEGAN)
        item.badges.add(badge)

        hero_data = HeroPageSerializer(item).data
        self.assertEqual(set(hero_data.keys()), {"id", "image", "name", "price", "slug"})

        detail_data = DishDetailsSerializer(item).data
        self.assertEqual(detail_data["badges"], [badge.id])
        self.assertEqual(detail_data["diet_type"], "vegan")

        full_data = MenuItemSerializer(item).data
        self.assertEqual(full_data["name"], "Garden Salad")


class MenuServiceTests(TestCase):
    def setUp(self):
        self.item1 = create_menu_item(name="Truffle Pasta", price="350.00", cuisine="italian", diet_type="veg")
        self.item2 = create_menu_item(name="Spicy Burger", price="150.00", cuisine="american", diet_type="nonveg")
        self.item3 = create_menu_item(name="Quinoa Bowl", price="250.00", cuisine="continental", diet_type="vegan")
        self.item4 = create_menu_item(name="Paneer Tikka", price="280.00", cuisine="northindian", diet_type="veg")
        self.unavailable = create_menu_item(name="Hidden Dish", price="100.00", is_available=False)
        self.deleted = create_menu_item(name="Deleted Dish", price="100.00", is_deleted=True)

    def test_get_hero_page_items_limits_to_three_and_searches(self):
        items = get_hero_page_items()
        self.assertEqual(items.count(), 3)

        searched = get_hero_page_items(search_query="Burger")
        self.assertEqual(list(searched), [self.item2])

    def test_get_cuisines_list(self):
        cuisines = get_cuisines_list()
        codes = {c["code"] for c in cuisines}
        self.assertIn("italian", codes)
        self.assertIn("american", codes)

    def test_get_filtered_menu_items(self):
        qs = get_filtered_menu_items(
            cuisines=["continental", "american"],
            diet_type=["vegan"],
            goal_value=400.0,
            sort_by="price_asc",
        )
        self.assertEqual(list(qs), [self.item3])

        qs_desc = get_filtered_menu_items(sort_by="price_desc")
        self.assertEqual(qs_desc.first(), self.item1)

    def test_get_dish_details_by_slug(self):
        self.assertEqual(get_dish_details_by_slug("truffle-pasta"), self.item1)
        self.assertIsNone(get_dish_details_by_slug("hidden-dish"))
        self.assertIsNone(get_dish_details_by_slug("deleted-dish"))

    def test_get_menu_item_by_identifier_and_soft_delete(self):
        self.assertEqual(get_menu_item_by_identifier(pk=self.item1.id), self.item1)
        self.assertEqual(get_menu_item_by_identifier(slug="truffle-pasta"), self.item1)
        self.assertEqual(get_menu_item_by_identifier(slug=str(self.item1.id)), self.item1)

        with self.assertRaises(ValueError):
            get_menu_item_by_identifier()

        soft_delete_menu_item(self.item1)
        self.item1.refresh_from_db()
        self.assertTrue(self.item1.is_deleted)


class MenuAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username="menuuser", email="menu@example.com", password="StrongPassword123!")
        self.auth_client = APIClient()
        refresh = RefreshToken.for_user(self.user)
        self.auth_client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")

        self.pizza = create_menu_item(name="Margherita Pizza", price="299.00", cuisine="italian", diet_type="veg")
        self.burger = create_menu_item(name="Classic Burger", price="150.00", cuisine="american", diet_type="nonveg")

    def test_hero_page_api(self):
        resp = self.client.get("/api/hero_page/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data["success"])
        self.assertEqual(len(resp.data["dish_details"]), 2)

        resp_empty = self.client.get("/api/hero_page/?search=NoSuchDishXYZ")
        self.assertEqual(resp_empty.status_code, status.HTTP_200_OK)
        self.assertFalse(resp_empty.data["success"])
        self.assertEqual(resp_empty.data["status"], status.HTTP_404_NOT_FOUND)

    def test_menu_card_api_filters_sorting_and_goal_validation(self):
        resp = self.client.get("/api/menu_card/?cuisine=italian&diettype=veg&goal=350&sort=price_asc")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp.data["dish_details"]), 1)
        self.assertEqual(resp.data["dish_details"][0]["slug"], "margherita-pizza")

        resp_desc = self.client.get("/api/menu_card/?sort=price_desc")
        self.assertEqual(resp_desc.data["dish_details"][0]["slug"], "margherita-pizza")

        self.assertEqual(self.client.get("/api/menu_card/?goal=-10").status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.client.get("/api/menu_card/?goal=200000").status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.client.get("/api/menu_card/?goal=abc").status_code, status.HTTP_400_BAD_REQUEST)

    def test_dish_details_api(self):
        resp = self.client.get(f"/api/dish_details/{self.pizza.slug}/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["data"]["name"], "Margherita Pizza")

        resp_404 = self.client.get("/api/dish_details/missing-dish-slug/")
        self.assertEqual(resp_404.status_code, status.HTTP_404_NOT_FOUND)

    def test_menu_item_list_api_requires_auth_and_paginates(self):
        unauth = self.client.get("/api/menu_item/")
        self.assertEqual(unauth.status_code, status.HTTP_401_UNAUTHORIZED)

        resp = self.auth_client.get("/api/menu_item/?limit=1&offset=0")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data["success"])
        self.assertEqual(resp.data["data"]["count"], 2)
        self.assertEqual(len(resp.data["data"]["results"]), 1)

    def test_menu_item_create_update_delete_apis_by_pk_and_slug(self):
        create_resp = self.client.post(
            "/api/menu_item/create/",
            {
                "name": "Avocado Toast",
                "price": "220.00",
                "is_available": True,
                "cuisine": "continental",
                "diet_type": "vegan",
                "image": generate_test_image(),
            },
            format="multipart",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        created_id = create_resp.data["data"]["id"]
        created_slug = create_resp.data["data"]["slug"]
        self.assertEqual(created_slug, "avocado-toast")

        bad_create = self.client.post("/api/menu_item/create/", {"name": "No Price"}, format="json")
        self.assertFalse(bad_create.data["success"])
        self.assertEqual(bad_create.data["status"], status.HTTP_400_BAD_REQUEST)

        upd_pk = self.client.put(f"/api/menu_item/update/{created_id}/", {"price": "240.00"}, format="json")
        self.assertTrue(upd_pk.data["success"])
        self.assertEqual(upd_pk.data["data"]["price"], "240.00")

        upd_slug = self.client.put(f"/api/menu_item/update/{created_slug}/", {"price": "255.00"}, format="json")
        self.assertTrue(upd_slug.data["success"])
        self.assertEqual(upd_slug.data["data"]["price"], "255.00")

        upd_404 = self.client.put("/api/menu_item/update/99999/", {"price": "100.00"}, format="json")
        self.assertFalse(upd_404.data["success"])
        self.assertEqual(upd_404.data["status"], status.HTTP_404_NOT_FOUND)

        del_slug = self.client.put(f"/api/menu_item/delete/{created_slug}/")
        self.assertTrue(del_slug.data["success"])
        self.assertTrue(MenuItem.objects.get(id=created_id).is_deleted)

        del_pk = self.client.put(f"/api/menu_item/delete/{self.burger.id}/")
        self.assertTrue(del_pk.data["success"])
        self.assertTrue(MenuItem.objects.get(id=self.burger.id).is_deleted)

        del_missing = self.client.put(f"/api/menu_item/delete/{self.burger.id}/")
        self.assertFalse(del_missing.data["success"])
        self.assertEqual(del_missing.data["status"], status.HTTP_404_NOT_FOUND)

