from django.db import transaction
from rest_framework import status
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import Contact
from .serializers import ContactSerializer


class ContactListAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    @transaction.atomic
    def get(self, request):
        try:
            contacts = Contact.objects.filter(is_deleted=False)
            paginator = LimitOffsetPagination()
            paginated_queryset = paginator.paginate_queryset(contacts, request)
            serializer = ContactSerializer(paginated_queryset, many=True)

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
                'message': 'Contact record fetched successfully',
                'data': paginated_response.data
            })
        except Exception as e:
            return Response({
                'success': False,
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'message': str(e)
            })


class ContactCreateAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def post(self, request):
        try:
            data = {
                "name": request.data.get("name"),
                "email": request.data.get("email"),
                "message": request.data.get("message")
            }

            serializer = ContactSerializer(data=data)
            if serializer.is_valid():
                serializer.save()
                return Response({
                    "success": True,
                    "status": status.HTTP_201_CREATED,
                    "message": "Contact created successfully"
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


class ContactUpdateAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def put(self, request, pk):
        try:
            contact = Contact.objects.get(pk=pk)
        except Contact.DoesNotExist:
            return Response({
                'success': False,
                'message': 'Contact not found',
                'status': status.HTTP_404_NOT_FOUND,
                'data': []
            })

        serializer = ContactSerializer(contact, data=request.data, partial=True)
        if serializer.is_valid():
            try:
                serializer.save()
                return Response({
                    'success': True,
                    'message': 'Contact updated successfully',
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


class ContactDeleteAPI(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def put(self, request, pk):
        try:
            try:
                contact = Contact.objects.get(pk=pk)
            except Contact.DoesNotExist:
                return Response({
                    'success': False,
                    'message': 'Contact not found',
                    'status': status.HTTP_404_NOT_FOUND,
                    'data': []
                })

            contact.is_deleted = True
            contact.save()
            return Response({
                'success': True,
                'message': 'Contact deleted successfully',
                'status': status.HTTP_200_OK
            })
        except Exception as e:
            return Response({
                'success': False,
                'message': 'Something went wrong. Please try again later',
                'status': status.HTTP_500_INTERNAL_SERVER_ERROR,
                'data': str(e)
            })
