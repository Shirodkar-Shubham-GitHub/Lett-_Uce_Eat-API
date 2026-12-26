from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.orders.models import Order
from apps.orders.serializers import OrderSerializer
from common.permissions import IsSessionHost, IsSessionParticipantOrHost

from .models import (
    SplitPayment,
    SplitRefund,
)
from .serializers import (
    SplitBillSessionSerializer,
    SplitContributionSerializer,
    SplitBillInvitationSerializer,
    RestaurantReservationSerializer,
    SplitPaymentSerializer,
    SplitPaymentLedgerSerializer,
    SplitRefundSerializer,
    RestaurantSettlementSerializer,
    CreateSessionRequestSerializer,
    UpdateAllocationsRequestSerializer,
    ConfirmPaymentRequestSerializer,
    JoinSessionRequestSerializer,
)
from .services import (
    create_split_session,
    update_draft_allocations,
    lock_split_session,
    cancel_split_session,
    generate_invitation,
    join_split_session,
    get_session_progress,
    request_restaurant_reservation,
    release_restaurant_reservation,
    initiate_contribution_payment,
    confirm_gateway_payment,
    process_razorpay_webhook,
    get_session_by_id,
    get_session_by_qr_token,
    get_session_contributions,
    get_session_payments,
    get_session_ledger_entries,
    SplitBillError,
)


# =====================================================================
# 1. SESSION MANAGEMENT VIEWS
# =====================================================================

class CreateSplitBillSessionAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request):
        serializer = CreateSessionRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                "success": False,
                "message": "Invalid split configuration.",
                "errors": serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            session = create_split_session(
                host=request.user,
                split_type=serializer.validated_data.get('split_type'),
                participant_count=serializer.validated_data.get('participant_count'),
                custom_allocations=serializer.validated_data.get('custom_allocations')
            )
            data = SplitBillSessionSerializer(session, context={'request': request}).data
            return Response({
                "success": True,
                "message": "Split Bill session created successfully in DRAFT state.",
                "data": data
            }, status=status.HTTP_201_CREATED)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as err:
            return Response({
                "success": False,
                "message": f"Unexpected error: {str(err)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class RetrieveSplitBillSessionAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionParticipantOrHost]
    authentication_classes = [JWTAuthentication]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        data = SplitBillSessionSerializer(session, context={'request': request}).data
        return Response({
            "success": True,
            "data": data
        }, status=status.HTTP_200_OK)


class UpdateDraftAllocationsAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionHost]
    authentication_classes = [JWTAuthentication]

    def put(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        serializer = UpdateAllocationsRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                "success": False,
                "message": "Invalid split allocation data.",
                "errors": serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            updated_session = update_draft_allocations(
                session=session,
                user=request.user,
                split_type=serializer.validated_data.get('split_type'),
                participant_count=serializer.validated_data.get('participant_count'),
                custom_allocations=serializer.validated_data.get('custom_allocations')
            )
            data = SplitBillSessionSerializer(updated_session, context={'request': request}).data
            return Response({
                "success": True,
                "message": "Allocations updated successfully.",
                "data": data
            }, status=status.HTTP_200_OK)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)


class LockSessionAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionHost]
    authentication_classes = [JWTAuthentication]

    def post(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        try:
            locked = lock_split_session(session, user=request.user)
            return Response({
                "success": True,
                "message": "Session allocations locked.",
                "status": locked.status
            }, status=status.HTTP_200_OK)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)


class CancelSessionAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionHost]
    authentication_classes = [JWTAuthentication]

    def post(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        reason = request.data.get("reason", "Cancelled by user.")
        try:
            cancelled_session = cancel_split_session(session, user=request.user, reason=reason)
            return Response({
                "success": True,
                "message": f"Session status is now {cancelled_session.status}.",
                "status": cancelled_session.status
            }, status=status.HTTP_200_OK)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)


class SessionProgressAPI(APIView):
    permission_classes = [AllowAny]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        progress_data = get_session_progress(session)
        return Response({
            "success": True,
            "data": progress_data
        }, status=status.HTTP_200_OK)


# =====================================================================
# 2. PARTICIPANT & QR VIEWS
# =====================================================================

class GenerateInvitationAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionHost]
    authentication_classes = [JWTAuthentication]

    def post(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        slot_number = request.data.get("slot_number")
        target_email = request.data.get("target_email")

        try:
            invitation = generate_invitation(
                session=session,
                user=request.user,
                slot_number=int(slot_number) if slot_number else None,
                target_email=target_email
            )
            data = SplitBillInvitationSerializer(invitation).data
            return Response({
                "success": True,
                "message": "Invitation generated successfully.",
                "data": data
            }, status=status.HTTP_201_CREATED)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)


class JoinSessionAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request):
        serializer = JoinSessionRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                "success": False,
                "message": "Invalid invitation payload.",
                "errors": serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            session, slot = join_split_session(
                invite_token=serializer.validated_data['invite_token'],
                user=request.user
            )
            return Response({
                "success": True,
                "message": f"Successfully joined session {session.id} as participant for slot {slot.slot_number}.",
                "session_id": str(session.id),
                "slot_number": slot.slot_number,
                "allocated_amount": str(slot.allocated_amount),
            }, status=status.HTTP_200_OK)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)


class ContributionListAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionParticipantOrHost]
    authentication_classes = [JWTAuthentication]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        contributions = get_session_contributions(session)
        serializer = SplitContributionSerializer(contributions, many=True)
        return Response({
            "success": True,
            "data": serializer.data
        }, status=status.HTTP_200_OK)


class ResolveQRTokenAPI(APIView):
    """
    Public QR Resolution endpoint.
    Retrieves the latest real-time status and outstanding balance of the session.
    Never stores fixed payment amounts or exposes private credentials.
    """
    permission_classes = [AllowAny]

    def get(self, request, qr_token):
        session = get_session_by_qr_token(qr_token)
        if not session:
            return Response({
                "success": False,
                "message": "Invalid or expired Split Bill QR code."
            }, status=status.HTTP_404_NOT_FOUND)

        progress = get_session_progress(session)
        contributions = get_session_contributions(session)
        contributions_data = SplitContributionSerializer(contributions, many=True).data

        return Response({
            "success": True,
            "session_id": str(session.id),
            "host_username": session.host.username,
            "status": session.status,
            "split_type": session.split_type,
            "currency": session.currency,
            "progress": progress,
            "slots": contributions_data,
            "can_accept_payments": session.status in ['READY_FOR_PAYMENT', 'COLLECTING', 'PARTIALLY_PAID'] and not session.is_expired(),
        }, status=status.HTTP_200_OK)


# =====================================================================
# 3. RESTAURANT RESERVATION VIEWS
# =====================================================================

class RequestReservationAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionHost]
    authentication_classes = [JWTAuthentication]

    def post(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        try:
            reservation = request_restaurant_reservation(session, user=request.user)
            data = RestaurantReservationSerializer(reservation).data
            return Response({
                "success": True,
                "message": "Restaurant reservation confirmed. Split Bill collection is now enabled.",
                "data": data
            }, status=status.HTTP_200_OK)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)


class ReservationStatusAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionParticipantOrHost]
    authentication_classes = [JWTAuthentication]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        if not hasattr(session, 'reservation'):
            return Response({
                "success": False,
                "message": "No reservation requested yet for this session."
            }, status=status.HTTP_404_NOT_FOUND)

        data = RestaurantReservationSerializer(session.reservation).data
        return Response({
            "success": True,
            "data": data
        }, status=status.HTTP_200_OK)


class ReleaseReservationAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionHost]
    authentication_classes = [JWTAuthentication]

    def post(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session or not hasattr(session, 'reservation'):
            return Response({
                "success": False,
                "message": "Reservation not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        reason = request.data.get("reason", "Released by host.")
        released = release_restaurant_reservation(session.reservation, reason=reason)
        return Response({
            "success": True,
            "message": "Restaurant reservation has been released.",
            "data": RestaurantReservationSerializer(released).data
        }, status=status.HTTP_200_OK)


# =====================================================================
# 4. PAYMENT & WEBHOOK VIEWS
# =====================================================================

class InitiatePaymentAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request):
        session_id = request.data.get("session_id")
        slot_number = request.data.get("slot_number")
        idempotency_key = request.data.get("idempotency_key")

        if not session_id or not slot_number:
            return Response({
                "success": False,
                "message": "session_id and slot_number are required."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            result = initiate_contribution_payment(
                session_id=session_id,
                slot_number=int(slot_number),
                user=request.user,
                idempotency_key=idempotency_key
            )
            return Response({
                "success": True,
                "message": "Payment order initiated successfully.",
                "data": result
            }, status=status.HTTP_201_CREATED)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as err:
            return Response({
                "success": False,
                "message": f"Payment initiation error: {str(err)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ConfirmPaymentAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def post(self, request):
        serializer = ConfirmPaymentRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                "success": False,
                "message": "Invalid payment confirmation details.",
                "errors": serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            payment = confirm_gateway_payment(
                gateway_order_id=serializer.validated_data['razorpay_order_id'],
                gateway_payment_id=serializer.validated_data['razorpay_payment_id'],
                gateway_signature=serializer.validated_data['razorpay_signature'],
                user=request.user
            )
            return Response({
                "success": True,
                "message": "Payment confirmed and verified.",
                "data": SplitPaymentSerializer(payment).data
            }, status=status.HTTP_200_OK)
        except SplitBillError as err:
            return Response({
                "success": False,
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as err:
            return Response({
                "success": False,
                "message": f"Payment confirmation error: {str(err)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class PaymentStatusAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request, payment_id):
        payment = SplitPayment.objects.filter(id=payment_id).first()
        if not payment:
            return Response({
                "success": False,
                "message": "Payment not found."
            }, status=status.HTTP_404_NOT_FOUND)

        return Response({
            "success": True,
            "data": SplitPaymentSerializer(payment).data
        }, status=status.HTTP_200_OK)


class RazorpayWebhookAPI(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        signature = request.headers.get('X-Razorpay-Signature', '')
        raw_body = request.body

        try:
            result = process_razorpay_webhook(raw_body=raw_body, signature=signature)
            return Response(result, status=status.HTTP_200_OK)
        except SplitBillError as err:
            return Response({
                "status": "error",
                "message": str(err)
            }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as err:
            return Response({
                "status": "error",
                "message": f"Webhook processing failure: {str(err)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class PaymentHistoryAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionParticipantOrHost]
    authentication_classes = [JWTAuthentication]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        payments = get_session_payments(session)
        ledger_entries = get_session_ledger_entries(session)

        return Response({
            "success": True,
            "payments": SplitPaymentSerializer(payments, many=True).data,
            "ledger": SplitPaymentLedgerSerializer(ledger_entries, many=True).data
        }, status=status.HTTP_200_OK)


# =====================================================================
# 5. ORDER FINALIZATION VIEWS
# =====================================================================

class FinalizationStatusAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionParticipantOrHost]
    authentication_classes = [JWTAuthentication]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        return Response({
            "success": True,
            "session_id": str(session.id),
            "status": session.status,
            "finalized_order_reference": session.finalized_order_reference,
            "is_finalized": session.status == 'COMPLETED',
        }, status=status.HTTP_200_OK)


class AssociatedOrdersAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionParticipantOrHost]
    authentication_classes = [JWTAuthentication]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        if not session.finalized_order_reference:
            return Response({
                "success": True,
                "message": "Order has not been finalized yet.",
                "orders": []
            }, status=status.HTTP_200_OK)

        orders = Order.objects.filter(razorpay_order_id=session.finalized_order_reference)
        return Response({
            "success": True,
            "orders": OrderSerializer(orders, many=True).data
        }, status=status.HTTP_200_OK)


# =====================================================================
# 6. REFUNDS & SETTLEMENT VIEWS
# =====================================================================

class RefundStatusAPI(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request, refund_id):
        refund = SplitRefund.objects.filter(id=refund_id).first()
        if not refund:
            return Response({
                "success": False,
                "message": "Refund record not found."
            }, status=status.HTTP_404_NOT_FOUND)

        return Response({
            "success": True,
            "data": SplitRefundSerializer(refund).data
        }, status=status.HTTP_200_OK)


class RefundHistoryAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionParticipantOrHost]
    authentication_classes = [JWTAuthentication]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        refunds = SplitRefund.objects.filter(payment__session=session).select_related('actual_payer', 'payment')
        return Response({
            "success": True,
            "refunds": SplitRefundSerializer(refunds, many=True).data
        }, status=status.HTTP_200_OK)


class SettlementStatusAPI(APIView):
    permission_classes = [IsAuthenticated, IsSessionHost]
    authentication_classes = [JWTAuthentication]

    def get(self, request, session_id):
        session = get_session_by_id(session_id)
        if not session:
            return Response({
                "success": False,
                "message": "Split Bill session not found."
            }, status=status.HTTP_404_NOT_FOUND)

        self.check_object_permissions(request, session)
        settlement = getattr(session, 'settlement', None)
        if not settlement:
            return Response({
                "success": False,
                "message": "No settlement record exists for this session."
            }, status=status.HTTP_404_NOT_FOUND)

        return Response({
            "success": True,
            "data": RestaurantSettlementSerializer(settlement).data
        }, status=status.HTTP_200_OK)
