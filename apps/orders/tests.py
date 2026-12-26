import io
from datetime import date
from decimal import Decimal
from unittest.mock import patch, MagicMock
import razorpay
from PIL import Image
from django.core import mail
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from rest_framework import status
from rest_framework_simplejwt.tokens import RefreshToken

from apps.cart.models import Cart
from apps.menu.models import MenuItem
from apps.orders.models import Order, PastOrder, OrderStatus
from apps.orders.serializers import OrderSerializer, PastOrderSerializer
from apps.orders.services import (
    initiate_razorpay_order,
    create_orders_from_cart,
    verify_razorpay_payment,
    confirm_orders_and_clear_cart,
    get_active_orders_for_user,
    get_past_orders_for_user,
)

User = get_user_model()


def generate_test_image():
    file = io.BytesIO()
    image = Image.new('RGB', (100, 100), color='green')
    image.save(file, 'jpeg')
    file.seek(0)
    return SimpleUploadedFile('test_dish.jpg', file.getvalue(), content_type='image/jpeg')


class FoodOrderingAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username='foodlover',
            email='foodlover@example.com',
            password='SecurePassword123!'
        )
        self.pizza = MenuItem.objects.create(
            name='Margherita Pizza',
            price=299.00,
            image=generate_test_image(),
            cuisine='italian',
            diet_type='veg'
        )
        self.burger = MenuItem.objects.create(
            name='Classic Chicken Burger',
            price=199.00,
            image=generate_test_image(),
            cuisine='american',
            diet_type='nonveg'
        )

    # 1. Authentication
    def test_user_registration(self):
        payload = {
            'username': 'newuser',
            'email': 'newuser@example.com',
            'password': 'Password987!'
        }
        resp = self.client.post('/api/register/', payload, format='json')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp.data.get('success'))

    def test_jwt_token_obtain_and_refresh(self):
        resp = self.client.post('/api/token/', {
            'username': 'foodlover',
            'password': 'SecurePassword123!'
        }, format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn('access', resp.data)
        self.assertIn('refresh', resp.data)

        refresh_token = resp.data['refresh']
        refresh_resp = self.client.post('/api/token/refresh/', {
            'refresh': refresh_token
        }, format='json')
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn('access', refresh_resp.data)

    # 2. Public Menu Endpoints
    def test_hero_page(self):
        resp = self.client.get('/api/hero_page/')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data.get('success'))
        self.assertIn('cuisines', resp.data)
        self.assertIn('dish_details', resp.data)

    def test_menu_card_filtering_and_sorting(self):
        # Search query
        resp_search = self.client.get('/api/menu_card/?search=pizza')
        self.assertEqual(resp_search.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp_search.data['dish_details']), 1)

        # Filter by cuisine
        resp_cuisine = self.client.get('/api/menu_card/?cuisine=italian')
        self.assertEqual(resp_cuisine.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp_cuisine.data['dish_details']), 1)

        # Filter by diet type
        resp_diet = self.client.get('/api/menu_card/?diettype=nonveg')
        self.assertEqual(resp_diet.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp_diet.data['dish_details']), 1)

        # Filter by price goal
        resp_goal = self.client.get('/api/menu_card/?goal=250')
        self.assertEqual(resp_goal.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp_goal.data['dish_details']), 1)

        # Sort by price ascending
        resp_sort = self.client.get('/api/menu_card/?sort=price_asc')
        self.assertEqual(resp_sort.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_sort.data['dish_details'][0]['name'], 'Classic Chicken Burger')

    # 3. Cart Operations
    def test_cart_lifecycle(self):
        self.client.force_authenticate(user=self.user)

        # Add item to cart
        add_resp = self.client.post(
            f'/api/dish_details/{self.pizza.slug}/add_to_cart/',
            {'quantity': 2},
            format='json'
        )
        self.assertEqual(add_resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(add_resp.data.get('success'))

        # Fetch cart
        cart_resp = self.client.get('/api/cart/')
        self.assertEqual(cart_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(cart_resp.data['data']), 1)
        self.assertEqual(cart_resp.data['total_cart_price'], 598.0)

        # Soft delete item from cart
        del_resp = self.client.put(f'/api/cart/delete/{self.pizza.slug}/')
        self.assertEqual(del_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(del_resp.data.get('success'))

        # Check cart is empty
        cart_empty = self.client.get('/api/cart/')
        self.assertEqual(cart_empty.status_code, status.HTTP_200_OK)
        self.assertEqual(cart_empty.data.get('message'), 'No records found')

    def test_cart_clear(self):
        self.client.force_authenticate(user=self.user)
        self.client.post(
            f'/api/dish_details/{self.pizza.slug}/add_to_cart/',
            {'quantity': 1},
            format='json'
        )
        clear_resp = self.client.post('/api/cart/clear/')
        self.assertEqual(clear_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(clear_resp.data.get('success'))

    # 4. Menu Item CRUD
    def test_menu_item_create_update_delete(self):
        self.client.force_authenticate(user=self.user)

        # Create
        create_resp = self.client.post('/api/menu_item/create/', {
            'name': 'Pasta Alfredo',
            'price': 249.00,
            'image': generate_test_image(),
            'cuisine': 'italian',
            'diet_type': 'veg',
            'is_available': True,
        })
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        pasta_slug = create_resp.data['data']['slug']
        pasta_id = create_resp.data['data']['id']

        # Update by slug
        update_slug_resp = self.client.put(f'/api/menu_item/update/{pasta_slug}/', {
            'name': 'Creamy Pasta Alfredo',
            'price': 279.00
        }, format='json')
        self.assertEqual(update_slug_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(update_slug_resp.data['data']['name'], 'Creamy Pasta Alfredo')

        # Update by pk
        update_pk_resp = self.client.put(f'/api/menu_item/update/{pasta_id}/', {
            'price': 289.00
        }, format='json')
        self.assertEqual(update_pk_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(float(update_pk_resp.data['data']['price']), 289.00)

        # Delete by slug
        del_resp = self.client.put(f'/api/menu_item/delete/{pasta_slug}/')
        self.assertEqual(del_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(del_resp.data.get('success'))

    # 5. Orders Lifecycle
    def test_order_views(self):
        self.client.force_authenticate(user=self.user)

        # Active order
        active_order = Order.objects.create(
            user=self.user,
            dish=self.pizza,
            quantity=2,
            total_price=598.00,
            status=OrderStatus.CONFIRMED
        )
        active_resp = self.client.get('/api/order/')
        self.assertEqual(active_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(active_resp.data['data']['results']), 1)

        # Past order
        active_order.status = OrderStatus.DELIVERED
        active_order.save()
        past_resp = self.client.get('/api/past_order/')
        self.assertEqual(past_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(past_resp.data['past_orders_list']), 1)

    # 6. Contact Form CRUD
    def test_contact_flow(self):
        # Create (public)
        post_resp = self.client.post('/api/contact/create/', {
            'name': 'Jane Doe',
            'email': 'jane@example.com',
            'message': 'Can I cancel my order?'
        }, format='json')
        self.assertEqual(post_resp.status_code, status.HTTP_201_CREATED)

        # List (authenticated)
        self.client.force_authenticate(user=self.user)
        list_resp = self.client.get('/api/contact/')
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        contact_id = list_resp.data['data']['results'][0]['id']

        # Update
        put_resp = self.client.put(f'/api/contact/update/{contact_id}/', {
            'message': 'Updated message: Resolved!'
        }, format='json')
        self.assertEqual(put_resp.status_code, status.HTTP_200_OK)

        # Delete
        del_resp = self.client.put(f'/api/contact/delete/{contact_id}/')
        self.assertEqual(del_resp.status_code, status.HTTP_200_OK)

    # 7. Razorpay Order Creation and Payment Confirmation
    def test_order_creation_and_payment_confirmation(self):
        from unittest.mock import patch
        self.client.force_authenticate(user=self.user)

        # Add item to cart
        self.client.post(
            f'/api/dish_details/{self.pizza.slug}/add_to_cart/',
            {'quantity': 1},
            format='json'
        )

        with self.settings(RAZORPAY_KEY_ID='rzp_test_mock', RAZORPAY_KEY_SECRET='mock_secret'):
            with patch('apps.orders.views.razorpay.Client') as mock_razorpay:
                instance = mock_razorpay.return_value
                instance.order.create.return_value = {'id': 'order_rzp_12345'}
                instance.utility.verify_payment_signature.return_value = True
                instance.payment.fetch.return_value = {'status': 'captured'}

                # Create order
                create_resp = self.client.post('/api/order/create/')
                self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
                self.assertTrue(create_resp.data.get('success'))
                self.assertEqual(create_resp.data.get('razorpay_order_id'), 'order_rzp_12345')

                # Confirm payment
                confirm_resp = self.client.post('/api/order/confirm/', {
                    'razorpay_order_id': 'order_rzp_12345',
                    'razorpay_payment_id': 'pay_12345',
                    'razorpay_signature': 'dummy_sig'
                }, format='json')
                self.assertEqual(confirm_resp.status_code, status.HTTP_200_OK)
                self.assertTrue(confirm_resp.data.get('success'))

                # Check cart is cleared after payment
                cart_resp = self.client.get('/api/cart/')
                self.assertEqual(cart_resp.data.get('message'), 'No records found')


def _create_order_test_dish(name="Order Dish", price="260.00"):
    return MenuItem.objects.create(
        name=name,
        price=Decimal(str(price)),
        image=generate_test_image(),
        cuisine="continental",
        diet_type="veg",
    )


class OrdersModelAndSerializerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="ordermodel",
            email="ordermodel@example.com",
            password="StrongPassword123!",
        )
        self.dish = _create_order_test_dish(name="Paneer Butter Masala", price="260.00")

    def test_order_model_calculate_total_price_slug_and_past_order(self):
        order = Order.objects.create(user=self.user, dish=self.dish, quantity=2, total_price=Decimal("520.00"))
        self.assertEqual(order.calculate_total_price(), Decimal("520.00"))
        self.assertEqual(order.slug, "paneer-butter-masala")
        self.assertIn("Paneer Butter Masala", str(order))

        order_empty = Order.objects.create(user=self.user, dish=None, quantity=1, total_price=Decimal("100.00"))
        self.assertEqual(order_empty.calculate_total_price(), Decimal("100.00"))
        self.assertIn("No dish assigned", str(order_empty))

        past = PastOrder.objects.create(order=order, status="Delivered", delivery_date=date.today())
        self.assertIn(f"Past Order {order.id}", str(past))

    def test_order_serializers_and_validation(self):
        order = Order.objects.create(user=self.user, dish=self.dish, quantity=1, total_price=Decimal("260.00"))
        data = OrderSerializer(order).data
        self.assertEqual(data["status"], OrderStatus.PENDING)

        ser_bad = OrderSerializer(data={"status": ""})
        self.assertFalse(ser_bad.is_valid())

        past_data = PastOrderSerializer(order).data
        self.assertIn("updated_at", past_data)

        past_bad = PastOrderSerializer(data={"status": ""})
        self.assertFalse(past_bad.is_valid())


class OrdersServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="ordersvc",
            email="ordersvc@example.com",
            password="StrongPassword123!",
        )
        self.dish = _create_order_test_dish(name="Veg Biryani", price="200.00")

    @override_settings(RAZORPAY_KEY_ID="", RAZORPAY_KEY_SECRET="")
    def test_initiate_and_verify_demo_fallback(self):
        rzp_id, err = initiate_razorpay_order(400.0)
        self.assertIsNone(err)
        self.assertTrue(rzp_id.startswith("order_demo_"))

        valid, v_err = verify_razorpay_payment(rzp_id, "pay_demo_1", "sig_demo_1")
        self.assertTrue(valid)
        self.assertIsNone(v_err)

    @override_settings(RAZORPAY_KEY_ID="rzp_test_123", RAZORPAY_KEY_SECRET="real_secret_key", DEBUG=False)
    @patch("apps.orders.services.razorpay.Client")
    def test_initiate_razorpay_live_and_errors(self, mock_client_cls):
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client

        mock_client.order.create.return_value = {"id": "order_live_999"}
        rzp_id, err = initiate_razorpay_order(250.0)
        self.assertEqual(rzp_id, "order_live_999")
        self.assertIsNone(err)

        mock_client.order.create.side_effect = razorpay.errors.BadRequestError("Authentication failed")
        rzp_id2, err2 = initiate_razorpay_order(250.0)
        self.assertIsNone(rzp_id2)
        self.assertIn("authentication failed", err2.lower())

    @override_settings(RAZORPAY_KEY_ID="rzp_test_123", RAZORPAY_KEY_SECRET="real_secret_key")
    @patch("apps.orders.services.razorpay.Client")
    def test_verify_razorpay_live_branches(self, mock_client_cls):
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client

        mock_client.payment.fetch.return_value = {"status": "captured"}
        ok, err = verify_razorpay_payment("order_live_1", "pay_live_1", "sig_1")
        self.assertTrue(ok)
        self.assertIsNone(err)

        mock_client.payment.fetch.return_value = {"status": "authorized"}
        ok2, err2 = verify_razorpay_payment("order_live_1", "pay_live_1", "sig_1")
        self.assertFalse(ok2)
        self.assertIn("not captured", err2)

        mock_client.utility.verify_payment_signature.side_effect = razorpay.errors.SignatureVerificationError("bad sig")
        ok3, err3 = verify_razorpay_payment("order_live_1", "pay_live_1", "bad_sig")
        self.assertFalse(ok3)
        self.assertIn("Signature verification failed", err3)

    @override_settings(EMAIL_HOST_USER="noreply@lettuceeat.com", ADMIN_EMAIL="admin@lettuceeat.com")
    def test_create_confirm_and_list_orders(self):
        cart = Cart.objects.create(user=self.user, menu_item=self.dish, quantity=2)
        created = create_orders_from_cart(self.user, [cart], "order_demo_101")
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["total_price"], 400.0)

        orders, err = confirm_orders_and_clear_cart(self.user, "order_demo_101", "pay_demo_1", "sig_demo_1")
        self.assertIsNone(err)
        self.assertEqual(orders.count(), 1)
        self.assertEqual(orders.first().status, OrderStatus.CONFIRMED)
        self.assertEqual(Cart.objects.filter(user=self.user, is_deleted=False).count(), 0)
        self.assertEqual(len(mail.outbox), 2)

        self.assertEqual(get_active_orders_for_user(self.user).count(), 1)
        self.assertEqual(get_past_orders_for_user(self.user).count(), 0)

        order = orders.first()
        order.status = OrderStatus.DELIVERED
        order.save()
        self.assertEqual(get_active_orders_for_user(self.user).count(), 0)
        self.assertEqual(get_past_orders_for_user(self.user).count(), 1)


class OrdersAPITests(TestCase):
    def setUp(self):
        self.anon = APIClient()
        self.user = User.objects.create_user(
            username="orderapi",
            email="orderapi@example.com",
            password="StrongPassword123!",
        )
        self.client = APIClient()
        refresh = RefreshToken.for_user(self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
        self.dish = _create_order_test_dish(name="Farmhouse Pizza", price="300.00")

    def test_orders_require_auth(self):
        self.assertEqual(self.anon.post("/api/order/create/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.anon.post("/api/order/confirm/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.anon.get("/api/order/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.anon.get("/api/past_order/").status_code, status.HTTP_401_UNAUTHORIZED)

    @override_settings(RAZORPAY_KEY_ID="", RAZORPAY_KEY_SECRET="", EMAIL_HOST_USER="noreply@lettuceeat.com")
    def test_full_order_checkout_and_history_apis(self):
        empty_create = self.client.post("/api/order/create/")
        self.assertEqual(empty_create.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.post(f"/api/dish_details/{self.dish.slug}/add_to_cart/", {"quantity": 2}, format="json")

        create_resp = self.client.post("/api/order/create/")
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(create_resp.data["success"])
        self.assertEqual(create_resp.data["total_amount"], 600.0)
        rzp_order_id = create_resp.data["razorpay_order_id"]

        bad_confirm = self.client.post("/api/order/confirm/", {"razorpay_order_id": rzp_order_id}, format="json")
        self.assertEqual(bad_confirm.status_code, status.HTTP_400_BAD_REQUEST)

        not_found_confirm = self.client.post(
            "/api/order/confirm/",
            {
                "razorpay_order_id": "order_demo_missing",
                "razorpay_payment_id": "pay_demo_1",
                "razorpay_signature": "sig_demo_1",
            },
            format="json",
        )
        self.assertEqual(not_found_confirm.status_code, status.HTTP_404_NOT_FOUND)

        confirm_resp = self.client.post(
            "/api/order/confirm/",
            {
                "razorpay_order_id": rzp_order_id,
                "razorpay_payment_id": "pay_demo_999",
                "razorpay_signature": "sig_demo_999",
            },
            format="json",
        )
        self.assertEqual(confirm_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(confirm_resp.data["success"])
        self.assertEqual(Cart.objects.filter(user=self.user, is_deleted=False).count(), 0)

        active_resp = self.client.get("/api/order/")
        self.assertEqual(active_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(active_resp.data["data"]["count"], 1)

        Order.objects.filter(user=self.user).update(status=OrderStatus.DELIVERED)
        past_resp = self.client.get("/api/past_order/")
        self.assertEqual(past_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(past_resp.data["past_orders_list"]), 1)
