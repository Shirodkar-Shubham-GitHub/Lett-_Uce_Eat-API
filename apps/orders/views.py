import razorpay  # noqa: F401
from django.db import transaction
from rest_framework import status
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.cart.models import Cart
from .serializers import OrderSerializer, PastOrderSerializer
from .services import (
    initiate_razorpay_order,
    create_orders_from_cart,
    verify_razorpay_payment,
    confirm_orders_and_clear_cart,
    get_active_orders_for_user,
    get_past_orders_for_user,
)


class CreateOrderAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request):
        try:
            user = request.user
            cart_items = Cart.objects.filter(user=user, is_deleted=False)

            if not cart_items.exists():
                return Response({
                    'success': False,
                    'message': 'Your cart is empty.'
                }, status=status.HTTP_400_BAD_REQUEST)

            total_amount = sum([item.total_price() for item in cart_items])
            razorpay_order_id, error = initiate_razorpay_order(total_amount)
            if error:
                return Response({
                    'success': False,
                    'message': error
                }, status=status.HTTP_400_BAD_REQUEST)

            created_orders = create_orders_from_cart(user, cart_items, razorpay_order_id)

            return Response({
                'success': True,
                'message': 'Razorpay order created.',
                'razorpay_order_id': razorpay_order_id,
                'total_amount': float(total_amount),
                'orders': created_orders
            }, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({
                'success': False,
                'message': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ConfirmOrderPaymentAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request):
        try:
            user = request.user
            payment_id = request.data.get("razorpay_payment_id")
            order_id = request.data.get("razorpay_order_id")
            signature = request.data.get("razorpay_signature")

            if not all([payment_id, order_id, signature]):
                return Response({
                    "success": False,
                    "message": "Missing payment details."
                }, status=status.HTTP_400_BAD_REQUEST)

            valid, error = verify_razorpay_payment(order_id, payment_id, signature)
            if not valid:
                return Response({
                    "success": False,
                    "message": error
                }, status=status.HTTP_400_BAD_REQUEST)

            orders, err = confirm_orders_and_clear_cart(user, order_id, payment_id, signature)
            if err:
                return Response({
                    "success": False,
                    "message": err
                }, status=status.HTTP_404_NOT_FOUND)

            return Response({
                "success": True,
                "message": "Order payment confirmed successfully.",
                "orders": [
                    {
                        "order_id": o.id,
                        "dish": o.dish.name,
                        "quantity": o.quantity,
                        "total_price": float(o.total_price)
                    } for o in orders
                ]
            }, status=status.HTTP_200_OK)
        except Exception as e:
            return Response({
                "success": False,
                "message": str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ActiveOrderListAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    @transaction.atomic
    def get(self, request):
        try:
            orders = get_active_orders_for_user(request.user)
            paginator = LimitOffsetPagination()
            paginated_queryset = paginator.paginate_queryset(orders, request)
            serializer = OrderSerializer(paginated_queryset, many=True)

            if not serializer.data:
                return Response({
                    'success': False,
                    'message': 'No records found',
                    'status': status.HTTP_404_NOT_FOUND,
                    'data': []
                })

            paginated_response = paginator.get_paginated_response(serializer.data)
            return Response({
                'success': True,
                'status': status.HTTP_200_OK,
                'message': 'Order records fetched successfullly',
                'data': paginated_response.data
            })
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            })


class PastOrderListAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    @transaction.atomic
    def get(self, request):
        try:
            order_items = get_past_orders_for_user(request.user)
            serializer = PastOrderSerializer(order_items, many=True)

            if not serializer.data:
                return Response({
                    'success': False,
                    'message': 'No records found',
                    'status': status.HTTP_404_NOT_FOUND,
                    'data': []
                })

            return Response({
                'success': True,
                'status': status.HTTP_200_OK,
                'message': 'Data fetched successfully',
                'past_orders_list': serializer.data
            })
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            })
