from django.db import transaction
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.menu.models import MenuItem
from .serializers import CartSerializer, DishDetailsPageSerializer
from .services import (
    add_or_update_cart_item,
    soft_delete_user_cart_item,
    clear_user_cart,
    get_user_cart_items,
    calculate_cart_total,
)


class DishDetailsCreateAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    @transaction.atomic
    def post(self, request, slug):
        try:
            menu_item = MenuItem.objects.filter(slug=slug, is_deleted=False, is_available=True).first()
            if not menu_item:
                return Response({
                    'success': False,
                    'message': 'Menu item not found or unavailable',
                    'status': status.HTTP_404_NOT_FOUND,
                    'data': []
                })

            quantity = request.data.get('quantity', 1)
            if not isinstance(quantity, int) or quantity <= 0:
                return Response({
                    'success': False,
                    'message': 'Invalid quantity. Must be a positive integer.',
                    'status': status.HTTP_400_BAD_REQUEST
                })

            cart_item, created = add_or_update_cart_item(
                user=request.user,
                menu_item=menu_item,
                quantity=quantity
            )

            cart_serializer = DishDetailsPageSerializer(cart_item)
            return Response({
                'success': True,
                'status': status.HTTP_201_CREATED if created else status.HTTP_200_OK,
                'message': 'Item added to cart' if created else 'Cart updated',
                'data': cart_serializer.data
            }, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            })


class CartListAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    @transaction.atomic
    def get(self, request):
        try:
            cart_items = get_user_cart_items(request.user)
            serializer = CartSerializer(cart_items, many=True)

            if not serializer.data:
                return Response({
                    'success': False,
                    'message': 'No records found',
                    'status': status.HTTP_404_NOT_FOUND,
                    'data': []
                })

            total_cart_price = calculate_cart_total(cart_items)

            return Response({
                'success': True,
                'status': status.HTTP_200_OK,
                'message': 'Cart items fetched successfully',
                'data': serializer.data,
                'total_cart_price': total_cart_price
            })
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            })


class CartItemDeleteAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    @transaction.atomic
    def put(self, request, slug):
        try:
            success, error_message = soft_delete_user_cart_item(request.user, slug)
            if not success:
                return Response({
                    "success": False,
                    "message": error_message,
                    "status": status.HTTP_404_NOT_FOUND
                })

            return Response({
                "success": True,
                "message": "Cart item has been marked as deleted.",
                "status": status.HTTP_200_OK
            })
        except Exception as e:
            return Response({
                "success": False,
                "message": str(e),
                "status": status.HTTP_500_INTERNAL_SERVER_ERROR
            })


class CartClearAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    @transaction.atomic
    def post(self, request):
        clear_user_cart(request.user)
        return Response({
            'success': True,
            'message': 'Cart cleared successfully',
            'status': status.HTTP_200_OK
        })
