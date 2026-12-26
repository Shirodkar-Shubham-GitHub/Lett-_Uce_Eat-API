from django.db import transaction
from rest_framework import status
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import MenuItem
from .serializers import HeroPageSerializer, DishDetailsSerializer, MenuItemSerializer
from .services import (
    get_hero_page_items,
    get_cuisines_list,
    get_filtered_menu_items,
    get_dish_details_by_slug,
    get_menu_item_by_identifier,
    soft_delete_menu_item,
)


class HeroPageListAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def get(self, request):
        try:
            search_query = request.query_params.get('search', '').strip()
            menu_items = get_hero_page_items(search_query=search_query)
            serializer = HeroPageSerializer(menu_items, many=True)
            cuisines_response = get_cuisines_list()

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
                'cuisines': cuisines_response,
                'dish_details': serializer.data
            })
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            })


class MenuCardListAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def get(self, request):
        try:
            search_query = request.query_params.get('search', '').strip()
            cuisines = request.query_params.getlist('cuisine', [])
            diet_type = request.query_params.getlist('diettype', [])
            goal_value = request.query_params.get('goal', None)
            sort_by = request.query_params.get('sort', '').strip().lower()

            parsed_goal = None
            if goal_value is not None:
                try:
                    parsed_goal = float(goal_value)
                    if parsed_goal < 0 or parsed_goal > 100000:
                        return Response({"error": "Invalid goal value"}, status=status.HTTP_400_BAD_REQUEST)
                except ValueError:
                    return Response({"error": "Invalid goal value"}, status=status.HTTP_400_BAD_REQUEST)

            menu_items = get_filtered_menu_items(
                search_query=search_query,
                cuisines=cuisines,
                diet_type=diet_type,
                goal_value=parsed_goal,
                sort_by=sort_by
            )

            serializer = HeroPageSerializer(menu_items, many=True)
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
                'dish_details': serializer.data
            })
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            })


class DishDetailsAPI(APIView):
    permission_classes = [AllowAny]

    def get(self, request, slug):
        try:
            menu_item = get_dish_details_by_slug(slug)
            if not menu_item:
                return Response({
                    'success': False,
                    'message': 'Menu item not found or unavailable',
                    'status': status.HTTP_404_NOT_FOUND,
                    'data': {}
                }, status=status.HTTP_404_NOT_FOUND)

            serializer = DishDetailsSerializer(menu_item)
            return Response({
                'success': True,
                'status': status.HTTP_200_OK,
                'message': 'Dish details fetched successfully',
                'data': serializer.data
            }, status=status.HTTP_200_OK)
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class MenuItemListAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    @transaction.atomic
    def get(self, request):
        try:
            menu_items = MenuItem.objects.filter(is_deleted=False, is_available=True)
            paginator = LimitOffsetPagination()
            paginated_queryset = paginator.paginate_queryset(menu_items, request)
            serializer = MenuItemSerializer(paginated_queryset, many=True)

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
                'message': 'All Menu Items fetched successfuly',
                'data': paginated_response.data
            })
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            })


class MenuItemCreateAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def post(self, request):
        try:
            data = {
                "image": request.data.get("image"),
                "name": request.data.get("name"),
                "price": request.data.get("price"),
                "is_available": request.data.get("is_available"),
                "cuisine": request.data.get("cuisine"),
                "diet_type": request.data.get("diet_type"),
                "badges": request.data.get("badges", [])
            }

            serializer = MenuItemSerializer(data=data)
            if serializer.is_valid():
                serializer.save()
                return Response({
                    "success": True,
                    "status": status.HTTP_201_CREATED,
                    "message": "Menu Item created successfully",
                    "data": serializer.data
                }, status=status.HTTP_201_CREATED)
            else:
                return Response({
                    "success": False,
                    "status": status.HTTP_400_BAD_REQUEST,
                    "message": "Please input valid data.",
                    "errors": serializer.errors
                })
        except Exception as e:
            return Response({
                "success": False,
                "status": status.HTTP_500_INTERNAL_SERVER_ERROR,
                "message": str(e)
            })


class MenuItemUpdateAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def put(self, request, slug=None, pk=None):
        try:
            menu_item = get_menu_item_by_identifier(slug=slug, pk=pk)
        except MenuItem.DoesNotExist:
            return Response({
                'success': False,
                'message': 'Menu Item record not found',
                'status': status.HTTP_404_NOT_FOUND,
                'data': []
            })
        except ValueError:
            return Response({
                'success': False,
                'message': 'Identifier is required',
                'status': status.HTTP_400_BAD_REQUEST
            }, status=status.HTTP_400_BAD_REQUEST)

        serializer = MenuItemSerializer(menu_item, data=request.data, partial=True)
        if serializer.is_valid():
            try:
                serializer.save()
                return Response({
                    'success': True,
                    'message': 'Menu item updated successfully',
                    'status': status.HTTP_200_OK,
                    'data': serializer.data
                })
            except Exception as e:
                return Response({
                    'success': False,
                    'message': 'Something went wrong',
                    'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                    'data': serializer.errors
                })
        else:
            return Response({
                'success': False,
                'message': 'Please enter valid input',
                'status': status.HTTP_400_BAD_REQUEST,
                'data': serializer.errors
            })


class MenuItemDeleteAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def put(self, request, slug=None, pk=None):
        try:
            menu_item = get_menu_item_by_identifier(slug=slug, pk=pk)
        except MenuItem.DoesNotExist:
            return Response({
                'success': False,
                'message': 'Menu Item record not found',
                'status': status.HTTP_404_NOT_FOUND,
                'data': []
            })
        except ValueError:
            return Response({
                'success': False,
                'message': 'Identifier is required',
                'status': status.HTTP_400_BAD_REQUEST
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            soft_delete_menu_item(menu_item)
            return Response({
                'success': True,
                'message': 'Menu Item deleted successfully',
                'status': status.HTTP_200_OK
            })
        except Exception as e:
            return Response({
                'success': False,
                'message': 'Something went wrong. Please try again later',
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'data': str(e)
            })
