import io
import json
import uuid
import hmac
import hashlib
from decimal import Decimal
from datetime import timedelta
from unittest.mock import patch, MagicMock
from PIL import Image

from django.test import TestCase, override_settings
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status
from rest_framework_simplejwt.tokens import RefreshToken

from apps.menu.models import MenuItem
from apps.cart.models import Cart
from apps.orders.models import Order, OrderStatus
from apps.split_bill.models import (
    SplitPayment,
    SplitPaymentLedger,
    SplitRefund,
    SplitSessionStatus,
    SplitType,
    ContributionStatus,
    ReservationStatus,
    PaymentStatus,
    RefundStatus,
    RefundReason,
    LedgerEntryType,
    InvalidStateTransitionError,
    SessionExpiredError,
    ReservationExpiredError,
    ReservationUnavailableError,
    SlotAlreadyClaimedError,
    SplitBillValidationError,
)
from apps.split_bill.qr import generate_qr_token, get_session_by_qr_token, get_qr_resolve_url
from apps.split_bill.services import (
    calculate_equal_allocations,
    create_split_session,
    update_draft_allocations,
    lock_split_session,
    generate_invitation,
    join_split_session,
    get_session_progress,
    request_restaurant_reservation,
    validate_reservation_active,
    initiate_contribution_payment,
    confirm_gateway_payment,
    process_razorpay_webhook,
    finalize_order_for_session,
    initiate_session_refunds,
    retry_failed_refunds,
    reconcile_split_session,
)
from apps.split_bill.tasks import (
    expire_stale_sessions,
    run_all_split_bill_maintenance_tasks,
)

User = get_user_model()


def generate_test_image():
    file = io.BytesIO()
    image = Image.new('RGB', (100, 100), color='green')
    image.save(file, 'jpeg')
    file.seek(0)
    return SimpleUploadedFile('dish.jpg', file.getvalue(), content_type='image/jpeg')


class SplitBillMasterTestSuite(TestCase):
    def setUp(self):
        self.client = APIClient()

        # Users
        self.host = User.objects.create_user(
            username='host_user',
            email='host@example.com',
            password='HostPassword123!'
        )
        self.participant_b = User.objects.create_user(
            username='user_b',
            email='user_b@example.com',
            password='UserBPassword123!'
        )
        self.participant_c = User.objects.create_user(
            username='user_c',
            email='user_c@example.com',
            password='UserCPassword123!'
        )
        self.participant_d = User.objects.create_user(
            username='user_d',
            email='user_d@example.com',
            password='UserDPassword123!'
        )
        self.outsider = User.objects.create_user(
            username='outsider',
            email='outsider@example.com',
            password='OutsiderPassword123!'
        )

        # Menu Items
        self.pizza = MenuItem.objects.create(
            name='Gourmet Truffle Pizza',
            price=Decimal('1200.00'),
            image=generate_test_image(),
            cuisine='italian',
            diet_type='veg',
            is_available=True
        )
        self.salad = MenuItem.objects.create(
            name='Mediterranean Salad',
            price=Decimal('800.00'),
            image=generate_test_image(),
            cuisine='continental',
            diet_type='veg',
            is_available=True
        )

        # Populate host's cart: Total ₹2000.00
        Cart.objects.create(user=self.host, menu_item=self.pizza, quantity=1)
        Cart.objects.create(user=self.host, menu_item=self.salad, quantity=1)

        # Mock Razorpay Client to prevent live financial calls and guarantee isolation
        self.mock_rzp_patcher = patch('apps.split_bill.payments.get_razorpay_client')
        self.mock_get_client = self.mock_rzp_patcher.start()
        self.mock_rzp_client = MagicMock()
        self.mock_get_client.return_value = self.mock_rzp_client
        self.mock_rzp_client.order.create.side_effect = lambda data: {'id': f"order_split_demo_{uuid.uuid4().hex[:10]}"}
        self.mock_rzp_client.utility.verify_payment_signature.return_value = True
        self.mock_rzp_client.payment.refund.return_value = {'id': f"rfnd_demo_{uuid.uuid4().hex[:10]}"}
        self.addCleanup(self.mock_rzp_patcher.stop)

        self.mock_refund_patcher = patch('apps.split_bill.refunds.get_razorpay_client')
        self.mock_get_refund_client = self.mock_refund_patcher.start()
        self.mock_get_refund_client.return_value = self.mock_rzp_client
        self.addCleanup(self.mock_refund_patcher.stop)

    # =========================================================================
    # PHASE 1 TESTS: CORE SPLIT BILL & ALLOCATION
    # =========================================================================

    def test_01_equal_allocation_and_decimal_rounding(self):
        """
        Scenario 1 & 2: Equal allocation division and exact integer paise rounding.
        ₹2,000 divided by 4 = ₹500.00 each.
        ₹100 divided by 3 = ₹33.34, ₹33.33, ₹33.33 (Sum is exact to the paisa).
        """
        session = create_split_session(
            host=self.host,
            split_type=SplitType.EQUAL,
            participant_count=4
        )
        self.assertEqual(session.total_payable_amount, Decimal('2000.00'))
        self.assertEqual(session.participant_count, 4)
        self.assertEqual(session.status, SplitSessionStatus.DRAFT)

        contributions = session.contributions.all().order_by('slot_number')
        self.assertEqual(contributions.count(), 4)
        for c in contributions:
            self.assertEqual(c.allocated_amount, Decimal('500.00'))
        self.assertEqual(sum(c.allocated_amount for c in contributions), Decimal('2000.00'))

        # Test rounding on odd paise: create a 3-way split of ₹100
        Cart.objects.filter(user=self.host).delete()
        odd_item = MenuItem.objects.create(
            name='Odd Item',
            price=Decimal('100.00'),
            image=generate_test_image(),
            is_available=True
        )
        Cart.objects.create(user=self.host, menu_item=odd_item, quantity=1)
        session.transition_to(SplitSessionStatus.CANCELLED)

        odd_session = create_split_session(
            host=self.host,
            split_type=SplitType.EQUAL,
            participant_count=3
        )
        odd_contributions = list(odd_session.contributions.all().order_by('slot_number'))
        self.assertEqual(odd_contributions[0].allocated_amount, Decimal('33.34'))
        self.assertEqual(odd_contributions[1].allocated_amount, Decimal('33.33'))
        self.assertEqual(odd_contributions[2].allocated_amount, Decimal('33.33'))
        self.assertEqual(sum(c.allocated_amount for c in odd_contributions), Decimal('100.00'))

    def test_02_custom_allocation_validation(self):
        """
        Scenario: Custom splitting (e.g. ₹500, ₹700, ₹300, ₹500 = ₹2,000).
        Rejects invalid custom allocation sums.
        """
        session = create_split_session(
            host=self.host,
            split_type=SplitType.CUSTOM,
            participant_count=4,
            custom_allocations=[Decimal('500.00'), Decimal('700.00'), Decimal('300.00'), Decimal('500.00')]
        )
        self.assertEqual(session.contributions.count(), 4)
        allocations = [c.allocated_amount for c in session.contributions.all().order_by('slot_number')]
        self.assertEqual(allocations, [Decimal('500.00'), Decimal('700.00'), Decimal('300.00'), Decimal('500.00')])

        session.transition_to(SplitSessionStatus.CANCELLED)
        with self.assertRaises(SplitBillValidationError):
            create_split_session(
                host=self.host,
                split_type=SplitType.CUSTOM,
                participant_count=4,
                custom_allocations=[Decimal('500.00'), Decimal('500.00'), Decimal('500.00'), Decimal('400.00')]
            )

    def test_03_participant_limits(self):
        """Scenario 3: Minimum 2 participants, maximum 4 participants initially."""
        with self.assertRaises(SplitBillValidationError):
            create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=1)

        with self.assertRaises(SplitBillValidationError):
            create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=5)

    def test_04_one_qr_per_session_and_security(self):
        """
        Scenario 4 & 5: Exactly ONE QR per session that remains constant.
        QR resolves to latest outstanding balance without exposing sensitive info.
        """
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=4)
        initial_qr_token = session.qr_token
        self.assertTrue(len(initial_qr_token) >= 32)

        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        session.refresh_from_db()
        self.assertEqual(session.qr_token, initial_qr_token)

        resp = self.client.get(f'/api/split-bill/qr/{initial_qr_token}/')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data['success'])
        self.assertEqual(resp.data['progress']['total_amount'], '2000.00')
        self.assertEqual(resp.data['progress']['remaining_amount'], '2000.00')
        self.assertEqual(resp.data['progress']['settled_slots'], 0)
        self.assertEqual(resp.data['progress']['progress'], '0/4')
        self.assertNotIn('password', json.dumps(resp.data))
        self.assertNotIn('secret', json.dumps(resp.data).lower())

    def test_05_duplicate_active_session_prevention(self):
        """Scenario 6: Host cannot create multiple simultaneously active Split Bill sessions."""
        create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        with self.assertRaises(SplitBillValidationError):
            create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)

    def test_06_draft_allocations_update_and_lock(self):
        """Host can update allocations in DRAFT and lock. Non-host cannot."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        self.assertEqual(session.contributions.count(), 2)

        with self.assertRaises(SplitBillValidationError):
            update_draft_allocations(session, user=self.participant_b, split_type=SplitType.EQUAL, participant_count=3)

        update_draft_allocations(session, user=self.host, split_type=SplitType.EQUAL, participant_count=4)
        session.refresh_from_db()
        self.assertEqual(session.participant_count, 4)
        self.assertEqual(session.contributions.count(), 4)

        lock_split_session(session, user=self.host)
        session.refresh_from_db()
        self.assertEqual(session.status, SplitSessionStatus.LOCKED)

        with self.assertRaises(InvalidStateTransitionError):
            update_draft_allocations(session, user=self.host, split_type=SplitType.EQUAL, participant_count=2)

    def test_07_invitation_generation_and_joining(self):
        """Participant invitations, joining, and duplicate joining prevention."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=4)
        invitation = generate_invitation(session, user=self.host, slot_number=2, target_email='user_b@example.com')
        self.assertFalse(invitation.is_used)

        joined_session, slot = join_split_session(invitation.invite_token, user=self.participant_b)
        self.assertEqual(joined_session.id, session.id)
        self.assertEqual(slot.slot_number, 2)
        self.assertEqual(slot.assigned_participant, self.participant_b)

        invitation.refresh_from_db()
        self.assertTrue(invitation.is_used)
        self.assertEqual(invitation.used_by, self.participant_b)

    # =========================================================================
    # PHASE 2 TESTS: RESTAURANT RESERVATION ENGINE
    # =========================================================================

    def test_08_restaurant_reservation_flow(self):
        """
        Phase 2: Validation of menu items, atomic reservation, freezing checkout,
        and enabling Split Bill collection.
        """
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=4)
        lock_split_session(session, user=self.host)

        reservation = request_restaurant_reservation(session, user=self.host, timeout_minutes=15)
        self.assertEqual(reservation.status, ReservationStatus.CONFIRMED)
        self.assertTrue(reservation.is_active())
        self.assertTrue(reservation.reservation_reference.startswith("RES-"))

        session.refresh_from_db()
        self.assertEqual(session.status, SplitSessionStatus.READY_FOR_PAYMENT)
        self.assertEqual(reservation.reserved_cart_snapshot['total_amount'], '2000.00')

    def test_09_restaurant_inventory_conflicts(self):
        """Scenario 14: If an item is unavailable or out of stock, reservation fails."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)

        self.pizza.is_available = False
        self.pizza.save()

        with self.assertRaises(ReservationUnavailableError):
            request_restaurant_reservation(session, user=self.host)

        session.refresh_from_db()
        self.assertNotEqual(session.status, SplitSessionStatus.READY_FOR_PAYMENT)
        self.assertNotEqual(session.status, SplitSessionStatus.COLLECTING)
        self.assertFalse(hasattr(session, 'reservation') and session.reservation.is_active())

    def test_10_reservation_expiry(self):
        """Scenario 13: Reservation expiry stops further collection."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        reservation = request_restaurant_reservation(session, user=self.host)

        reservation.expires_at = timezone.now() - timedelta(minutes=1)
        reservation.save()

        self.assertFalse(reservation.is_active())
        with self.assertRaises(ReservationExpiredError):
            validate_reservation_active(session)

    # =========================================================================
    # PHASE 3 TESTS: COMPLETE PAYMENT ENGINE
    # =========================================================================

    def test_11_multi_contributor_payments_and_ledger(self):
        """Multi-contributor checkout: 4 slots paid independently."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=4)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        pay1 = initiate_contribution_payment(session.id, slot_number=1, user=self.host)
        confirm_gateway_payment(
            gateway_order_id=pay1['gateway_order_id'],
            gateway_payment_id="pay_demo_host_1",
            gateway_signature="sig_demo_1"
        )

        session.refresh_from_db()
        self.assertEqual(session.status, SplitSessionStatus.PARTIALLY_PAID)

        ledger_entries = SplitPaymentLedger.objects.filter(session=session)
        self.assertEqual(ledger_entries.count(), 1)
        self.assertEqual(ledger_entries.first().entry_type, LedgerEntryType.COLLECTION)
        self.assertEqual(ledger_entries.first().amount, Decimal('500.00'))
        self.assertEqual(ledger_entries.first().balance_after, Decimal('500.00'))

        progress = get_session_progress(session)
        self.assertEqual(progress['confirmed_amount'], '500.00')
        self.assertEqual(progress['remaining_amount'], '1500.00')
        self.assertEqual(progress['progress'], '1/4')

    def test_12_participant_covering_another_share(self):
        """
        Scenario 7: Any participant may cover another participant's unpaid share.
        Original assigned participant is preserved; actual payer is recorded.
        """
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=4)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        slot4 = session.contributions.get(slot_number=4)
        slot4.assigned_participant = self.participant_d
        slot4.save()

        pay_cover = initiate_contribution_payment(session.id, slot_number=4, user=self.host)
        self.assertTrue(pay_cover['is_covering_another'])
        self.assertEqual(pay_cover['actual_payer'], 'host_user')

        confirm_gateway_payment(
            gateway_order_id=pay_cover['gateway_order_id'],
            gateway_payment_id="pay_demo_cover_4",
            gateway_signature="sig_demo_4"
        )

        slot4.refresh_from_db()
        self.assertEqual(slot4.status, ContributionStatus.PAID)
        self.assertEqual(slot4.assigned_participant, self.participant_d)

        payment = SplitPayment.objects.get(gateway_order_id=pay_cover['gateway_order_id'])
        self.assertEqual(payment.actual_payer, self.host)

    def test_13_concurrent_payment_locking(self):
        """Scenario 8: Prevent concurrent double-payments on the same contribution slot."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        initiate_contribution_payment(session.id, slot_number=2, user=self.participant_b)

        with self.assertRaises(SlotAlreadyClaimedError):
            initiate_contribution_payment(session.id, slot_number=2, user=self.host)

    def test_14_overpayment_prevention(self):
        """Scenario 12: Never collect more than the final payable checkout amount."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        pay1 = initiate_contribution_payment(session.id, slot_number=1, user=self.host)
        confirm_gateway_payment(pay1['gateway_order_id'], "pay_1", "sig_1")

        pay2 = initiate_contribution_payment(session.id, slot_number=2, user=self.participant_b)
        confirm_gateway_payment(pay2['gateway_order_id'], "pay_2", "sig_2")

        session.refresh_from_db()
        self.assertEqual(session.status, SplitSessionStatus.COMPLETED)

        with self.assertRaises(SplitBillValidationError):
            initiate_contribution_payment(session.id, slot_number=1, user=self.host)

    def test_15_duplicate_webhook_delivery(self):
        """Scenario 9: Duplicate webhook delivery is handled idempotently without duplicate credit."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        pay = initiate_contribution_payment(session.id, slot_number=1, user=self.host)

        webhook_payload = json.dumps({
            "event_id": "evt_webhook_test_123",
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_webhook_rzp_1",
                        "order_id": pay['gateway_order_id'],
                        "amount": 100000,
                        "status": "captured"
                    }
                }
            }
        }).encode('utf-8')

        webhook_secret = getattr(settings, 'RAZORPAY_WEBHOOK_SECRET', '') or getattr(settings, 'RAZORPAY_KEY_SECRET', '')
        valid_sig = ""
        if webhook_secret:
            valid_sig = hmac.new(webhook_secret.encode('utf-8'), webhook_payload, hashlib.sha256).hexdigest()

        res1 = process_razorpay_webhook(raw_body=webhook_payload, signature=valid_sig)
        self.assertEqual(res1['status'], 'success')

        ledger_count_after_first = SplitPaymentLedger.objects.filter(session=session).count()
        self.assertEqual(ledger_count_after_first, 1)

        res2 = process_razorpay_webhook(raw_body=webhook_payload, signature=valid_sig)
        self.assertEqual(res2['status'], 'duplicate_event_already_processed')

        ledger_count_after_second = SplitPaymentLedger.objects.filter(session=session).count()
        self.assertEqual(ledger_count_after_second, 1)

    def test_16_payment_after_checkout_expiry(self):
        """Scenario 11: Attempting payment after checkout session has expired is rejected."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        session.expires_at = timezone.now() - timedelta(minutes=1)
        session.save()

        with self.assertRaises(SessionExpiredError):
            initiate_contribution_payment(session.id, slot_number=1, user=self.host)

    # =========================================================================
    # PHASE 4 TESTS: RESTAURANT ORDER FINALIZATION
    # =========================================================================

    def test_17_order_finalization_after_full_payment(self):
        """Phase 4: Submit exactly ONE restaurant order after full payment confirmation."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        p1 = initiate_contribution_payment(session.id, 1, self.host)
        confirm_gateway_payment(p1['gateway_order_id'], "pay_p1", "sig_p1")

        p2 = initiate_contribution_payment(session.id, 2, self.participant_b)
        confirm_gateway_payment(p2['gateway_order_id'], "pay_p2", "sig_p2")

        session.refresh_from_db()
        self.assertEqual(session.status, SplitSessionStatus.COMPLETED)
        self.assertIsNotNone(session.finalized_order_reference)

        created_orders = Order.objects.filter(razorpay_order_id=session.finalized_order_reference)
        self.assertEqual(created_orders.count(), 2)
        for o in created_orders:
            self.assertEqual(o.status, OrderStatus.CONFIRMED)
            self.assertEqual(o.user, self.host)

        session.reservation.refresh_from_db()
        self.assertEqual(session.reservation.status, ReservationStatus.CONSUMED)

        self.assertFalse(Cart.objects.filter(user=self.host, is_deleted=False).exists())

        self.assertTrue(hasattr(session, 'settlement'))
        self.assertEqual(session.settlement.net_settlement_amount, Decimal('2000.00'))

    def test_18_duplicate_order_finalization_prevention(self):
        """Scenario 15: Prevent duplicate restaurant orders even if finalization is called repeatedly."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        p1 = initiate_contribution_payment(session.id, 1, self.host)
        confirm_gateway_payment(p1['gateway_order_id'], "pay_dup_1", "sig_dup_1")
        p2 = initiate_contribution_payment(session.id, 2, self.participant_b)
        confirm_gateway_payment(p2['gateway_order_id'], "pay_dup_2", "sig_dup_2")

        order_count_initial = Order.objects.filter(razorpay_order_id=session.checkout_reference).count()

        finalize_order_for_session(session)

        order_count_after_retry = Order.objects.filter(razorpay_order_id=session.checkout_reference).count()
        self.assertEqual(order_count_initial, order_count_after_retry)

    # =========================================================================
    # PHASE 5 TESTS: FAILURE, CANCELLATION & REFUNDS
    # =========================================================================

    def test_19_fourth_participant_never_pays_and_session_expires(self):
        """Scenario A: A, B, C pay; D never pays. Session expires."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=4)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        p1 = initiate_contribution_payment(session.id, 1, self.host)
        confirm_gateway_payment(p1['gateway_order_id'], "pay_exp_1", "sig_exp_1")

        p2 = initiate_contribution_payment(session.id, 2, self.participant_b)
        confirm_gateway_payment(p2['gateway_order_id'], "pay_exp_2", "sig_exp_2")

        p3 = initiate_contribution_payment(session.id, 3, self.participant_c)
        confirm_gateway_payment(p3['gateway_order_id'], "pay_exp_3", "sig_exp_3")

        session.expires_at = timezone.now() - timedelta(minutes=5)
        session.save()

        expire_stale_sessions()

        session.refresh_from_db()
        self.assertEqual(session.status, SplitSessionStatus.REFUNDED)

        refunds = SplitRefund.objects.filter(payment__session=session)
        self.assertEqual(refunds.count(), 3)
        refunded_users = {r.actual_payer for r in refunds}
        self.assertEqual(refunded_users, {self.host, self.participant_b, self.participant_c})
        for r in refunds:
            self.assertEqual(r.status, RefundStatus.SUCCESS)
            self.assertEqual(r.amount, Decimal('500.00'))

        refund_ledger_entries = SplitPaymentLedger.objects.filter(
            session=session,
            entry_type=LedgerEntryType.REFUND
        )
        self.assertEqual(refund_ledger_entries.count(), 3)

    def test_20_restaurant_rejection_triggers_full_refund(self):
        """Scenario 16: If restaurant reservation expires or rejects before order finalization."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        p1 = initiate_contribution_payment(session.id, 1, self.host)
        confirm_gateway_payment(p1['gateway_order_id'], "pay_rej_1", "sig_rej_1")

        session.reservation.expires_at = timezone.now() - timedelta(minutes=2)
        session.reservation.save()

        initiate_session_refunds(session, reason=RefundReason.RESERVATION_EXPIRED)

        session.refresh_from_db()
        self.assertEqual(session.status, SplitSessionStatus.REFUNDED)
        self.assertTrue(SplitRefund.objects.filter(payment__session=session).exists())

    def test_21_refund_retry_handling(self):
        """Scenario 18: Failed refund retry handling."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        p1 = initiate_contribution_payment(session.id, 1, self.host)
        payment = confirm_gateway_payment(p1['gateway_order_id'], "pay_retry_1", "sig_retry_1")

        refund = SplitRefund.objects.create(
            payment=payment,
            actual_payer=self.host,
            amount=payment.amount,
            reason=RefundReason.TIMEOUT_EXPIRY,
            status=RefundStatus.RETRY_PENDING,
            retry_count=1
        )

        retried = retry_failed_refunds()
        self.assertGreaterEqual(retried, 1)

        refund.refresh_from_db()
        self.assertEqual(refund.status, RefundStatus.SUCCESS)

    # =========================================================================
    # PHASE 6 TESTS: SECURITY & RECONCILIATION
    # =========================================================================

    def test_22_unauthorized_access_protection(self):
        """Scenario 19: Unauthorized users cannot modify allocations, lock, or cancel sessions."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)

        self.client.force_authenticate(user=self.outsider)

        resp = self.client.put(f'/api/split-bill/session/{session.id}/allocations/', {
            'split_type': 'EQUAL',
            'participant_count': 3
        }, format='json')
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

        resp = self.client.post(f'/api/split-bill/session/{session.id}/lock/')
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

        resp = self.client.post(f'/api/split-bill/session/{session.id}/reserve/')
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_23_reconciliation_audit(self):
        """Reconciliation validates that ledger balance and payment totals are strictly in balance."""
        session = create_split_session(host=self.host, split_type=SplitType.EQUAL, participant_count=2)
        lock_split_session(session, user=self.host)
        request_restaurant_reservation(session, user=self.host)

        p1 = initiate_contribution_payment(session.id, 1, self.host)
        confirm_gateway_payment(p1['gateway_order_id'], "pay_audit_1", "sig_audit_1")

        audit = reconcile_split_session(session)
        self.assertTrue(audit['is_balanced'])
        self.assertEqual(audit['discrepancy'], '0.00')

    # =========================================================================
    # REGRESSION TEST: EXISTING NORMAL CHECKOUT UNAFFECTED
    # =========================================================================

    def test_24_existing_normal_checkout_regression(self):
        """
        Scenario 20: Existing standard single-person checkout (/api/order/create/)
        continues to operate completely normally and without regression.
        """
        self.client.force_authenticate(user=self.host)

        resp = self.client.post('/api/order/create/')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp.data.get('success'))
        self.assertEqual(resp.data.get('total_amount'), 2000.0)
        self.assertEqual(len(resp.data.get('orders', [])), 2)


class SplitBillUnitTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(username="sb_host", email="sb_host@example.com", password="StrongPassword123!")
        self.guest = User.objects.create_user(username="sb_guest", email="sb_guest@example.com", password="StrongPassword123!")
        self.dish = MenuItem.objects.create(
            name="Truffle Fries",
            price=Decimal("100.00"),
            image=generate_test_image(),
            cuisine="continental",
            diet_type="veg",
        )

    def test_calculate_equal_allocations_handles_odd_paise(self):
        allocs = calculate_equal_allocations(Decimal("100.00"), 3)
        self.assertEqual(allocs, [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")])
        self.assertEqual(sum(allocs), Decimal("100.00"))

    def test_state_transition_validation_and_qr_helpers(self):
        Cart.objects.create(user=self.host, menu_item=self.dish, quantity=1)
        session = create_split_session(host=self.host, participant_count=2)

        with self.assertRaises(InvalidStateTransitionError):
            session.transition_to(SplitSessionStatus.COMPLETED)

        token = generate_qr_token()
        self.assertTrue(len(token) > 20)
        self.assertEqual(get_session_by_qr_token(session.qr_token), session)
        self.assertEqual(get_qr_resolve_url(session), f"/api/split-bill/qr/{session.qr_token}/")


class SplitBillAPITests(TestCase):
    def setUp(self):
        self.anon = APIClient()
        self.host = User.objects.create_user(username="host1", email="host1@example.com", password="StrongPassword123!")
        self.guest = User.objects.create_user(username="guest1", email="guest1@example.com", password="StrongPassword123!")
        self.outsider = User.objects.create_user(username="outsider1", email="outsider1@example.com", password="StrongPassword123!")

        self.host_client = APIClient()
        self.host_client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(self.host).access_token}")

        self.guest_client = APIClient()
        self.guest_client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(self.guest).access_token}")

        self.outsider_client = APIClient()
        self.outsider_client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(self.outsider).access_token}")

        self.dish = MenuItem.objects.create(
            name="Avocado Bowl",
            price=Decimal("250.00"),
            image=generate_test_image(),
            cuisine="continental",
            diet_type="veg",
        )
        Cart.objects.create(user=self.host, menu_item=self.dish, quantity=2)

    def test_create_retrieve_update_lock_and_progress_flow(self):
        self.assertEqual(
            self.anon.post("/api/split-bill/session/create/", {}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        bad_custom = self.host_client.post(
            "/api/split-bill/session/create/",
            {"split_type": "CUSTOM", "participant_count": 2, "custom_allocations": ["100.00", "100.00"]},
            format="json",
        )
        self.assertEqual(bad_custom.status_code, status.HTTP_400_BAD_REQUEST)

        create_resp = self.host_client.post(
            "/api/split-bill/session/create/",
            {"split_type": "EQUAL", "participant_count": 2},
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        session_id = create_resp.data["data"]["id"]
        qr_token = create_resp.data["data"]["qr_token"]

        self.assertEqual(self.host_client.get(f"/api/split-bill/session/{session_id}/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.outsider_client.get(f"/api/split-bill/session/{session_id}/").status_code, status.HTTP_403_FORBIDDEN)

        upd_resp = self.host_client.put(
            f"/api/split-bill/session/{session_id}/allocations/",
            {"split_type": "CUSTOM", "participant_count": 2, "custom_allocations": ["300.00", "200.00"]},
            format="json",
        )
        self.assertEqual(upd_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(upd_resp.data["data"]["split_type"], "CUSTOM")

        inv_resp = self.host_client.post(
            f"/api/split-bill/session/{session_id}/invite/",
            {"slot_number": 2, "target_email": "guest1@example.com"},
            format="json",
        )
        self.assertEqual(inv_resp.status_code, status.HTTP_201_CREATED)
        invite_token = inv_resp.data["data"]["invite_token"]

        join_resp = self.guest_client.post(
            "/api/split-bill/invitation/join/",
            {"invite_token": invite_token},
            format="json",
        )
        self.assertEqual(join_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(join_resp.data["slot_number"], 2)

        contrib_resp = self.guest_client.get(f"/api/split-bill/session/{session_id}/contributions/")
        self.assertEqual(contrib_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(contrib_resp.data["data"]), 2)

        qr_resp = self.anon.get(f"/api/split-bill/qr/{qr_token}/")
        self.assertEqual(qr_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(qr_resp.data["session_id"], session_id)

        prog_resp = self.anon.get(f"/api/split-bill/session/{session_id}/progress/")
        self.assertEqual(prog_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(prog_resp.data["data"]["total_amount"], "500.00")

        lock_resp = self.host_client.post(f"/api/split-bill/session/{session_id}/lock/")
        self.assertEqual(lock_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(lock_resp.data["status"], SplitSessionStatus.LOCKED)

    @override_settings(RAZORPAY_KEY_ID="", RAZORPAY_KEY_SECRET="", RAZORPAY_WEBHOOK_SECRET="whsec_test_123")
    def test_reservation_payment_webhook_finalization_and_settlement_apis(self):
        s_resp = self.host_client.post(
            "/api/split-bill/session/create/",
            {"split_type": "EQUAL", "participant_count": 2},
            format="json",
        )
        session_id = s_resp.data["data"]["id"]
        self.host_client.post(f"/api/split-bill/session/{session_id}/lock/")

        self.assertEqual(
            self.host_client.get(f"/api/split-bill/session/{session_id}/reservation/").status_code,
            status.HTTP_404_NOT_FOUND,
        )

        res_resp = self.host_client.post(f"/api/split-bill/session/{session_id}/reserve/")
        self.assertEqual(res_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(res_resp.data["data"]["status"], ReservationStatus.CONFIRMED)

        self.assertEqual(
            self.host_client.get(f"/api/split-bill/session/{session_id}/reservation/").status_code,
            status.HTTP_200_OK,
        )

        init1 = self.host_client.post(
            "/api/split-bill/payment/initiate/",
            {"session_id": session_id, "slot_number": 1, "idempotency_key": "k_slot1"},
            format="json",
        )
        self.assertEqual(init1.status_code, status.HTTP_201_CREATED)
        payment1_id = init1.data["data"]["payment_id"]
        gw_order1 = init1.data["data"]["gateway_order_id"]

        conf1 = self.host_client.post(
            "/api/split-bill/payment/confirm/",
            {
                "razorpay_order_id": gw_order1,
                "razorpay_payment_id": "pay_demo_slot1",
                "razorpay_signature": "sig_demo_slot1",
            },
            format="json",
        )
        self.assertEqual(conf1.status_code, status.HTTP_200_OK)
        self.assertEqual(conf1.data["data"]["status"], PaymentStatus.SUCCESS)

        p_stat = self.host_client.get(f"/api/split-bill/payment/{payment1_id}/status/")
        self.assertEqual(p_stat.status_code, status.HTTP_200_OK)
        self.assertEqual(p_stat.data["data"]["status"], PaymentStatus.SUCCESS)

        init2 = self.guest_client.post(
            "/api/split-bill/payment/initiate/",
            {"session_id": session_id, "slot_number": 2, "idempotency_key": "k_slot2"},
            format="json",
        )
        self.assertEqual(init2.status_code, status.HTTP_201_CREATED)
        gw_order2 = init2.data["data"]["gateway_order_id"]

        webhook_body = json.dumps({
            "event_id": "evt_test_slot2_001",
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_demo_webhook_slot2",
                        "order_id": gw_order2,
                    }
                }
            },
        }).encode("utf-8")
        wh_sig = hmac.new(b"whsec_test_123", webhook_body, hashlib.sha256).hexdigest()

        wh_resp = self.anon.post(
            "/api/split-bill/webhook/razorpay/",
            data=webhook_body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=wh_sig,
        )
        self.assertEqual(wh_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(wh_resp.data["status"], "success")

        hist_resp = self.host_client.get(f"/api/split-bill/session/{session_id}/history/")
        self.assertEqual(hist_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(hist_resp.data["payments"]), 2)
        self.assertEqual(len(hist_resp.data["ledger"]), 2)

        fin_resp = self.host_client.get(f"/api/split-bill/session/{session_id}/finalization/")
        self.assertEqual(fin_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(fin_resp.data["is_finalized"])

        orders_resp = self.host_client.get(f"/api/split-bill/session/{session_id}/orders/")
        self.assertEqual(orders_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(orders_resp.data["orders"]), 1)

        settle_resp = self.host_client.get(f"/api/split-bill/session/{session_id}/settlement/")
        self.assertEqual(settle_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(settle_resp.data["data"]["net_settlement_amount"], "500.00")

    @override_settings(RAZORPAY_KEY_ID="", RAZORPAY_KEY_SECRET="")
    def test_cancel_release_reservation_and_refund_apis(self):
        s_resp = self.host_client.post(
            "/api/split-bill/session/create/",
            {"split_type": "EQUAL", "participant_count": 2},
            format="json",
        )
        session_id = s_resp.data["data"]["id"]
        self.host_client.post(f"/api/split-bill/session/{session_id}/lock/")
        self.host_client.post(f"/api/split-bill/session/{session_id}/reserve/")

        init1 = self.host_client.post(
            "/api/split-bill/payment/initiate/",
            {"session_id": session_id, "slot_number": 1},
            format="json",
        )
        self.host_client.post(
            "/api/split-bill/payment/confirm/",
            {
                "razorpay_order_id": init1.data["data"]["gateway_order_id"],
                "razorpay_payment_id": "pay_demo_ref1",
                "razorpay_signature": "sig_demo_ref1",
            },
            format="json",
        )

        cancel_resp = self.host_client.post(
            f"/api/split-bill/session/{session_id}/cancel/",
            {"reason": "Plans changed"},
            format="json",
        )
        self.assertEqual(cancel_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_resp.data["status"], SplitSessionStatus.REFUNDED)

        refunds_resp = self.host_client.get(f"/api/split-bill/session/{session_id}/refunds/")
        self.assertEqual(refunds_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(refunds_resp.data["refunds"]), 1)
        refund_id = refunds_resp.data["refunds"][0]["id"]

        ref_stat = self.host_client.get(f"/api/split-bill/refund/{refund_id}/status/")
        self.assertEqual(ref_stat.status_code, status.HTTP_200_OK)
        self.assertEqual(ref_stat.data["data"]["status"], RefundStatus.SUCCESS)

        Cart.objects.create(user=self.guest, menu_item=self.dish, quantity=1)
        s2_resp = self.guest_client.post(
            "/api/split-bill/session/create/",
            {"split_type": "EQUAL", "participant_count": 2},
            format="json",
        )
        s2_id = s2_resp.data["data"]["id"]
        self.guest_client.post(f"/api/split-bill/session/{s2_id}/lock/")
        self.guest_client.post(f"/api/split-bill/session/{s2_id}/reserve/")

        rel_resp = self.guest_client.post(
            f"/api/split-bill/session/{s2_id}/reservation/release/",
            {"reason": "Host released"},
            format="json",
        )
        self.assertEqual(rel_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(rel_resp.data["data"]["status"], ReservationStatus.RELEASED)

    def test_maintenance_background_tasks(self):
        Cart.objects.create(user=self.host, menu_item=self.dish, quantity=1)
        session = create_split_session(host=self.host, participant_count=2)
        session.transition_to(SplitSessionStatus.LOCKED, reason="Lock before expiry test")
        session.expires_at = timezone.now() - timedelta(minutes=5)
        session.save(update_fields=["expires_at"])

        summary = run_all_split_bill_maintenance_tasks()
        self.assertEqual(summary["expired_sessions"], 1)
        session.refresh_from_db()
        self.assertEqual(session.status, SplitSessionStatus.EXPIRED)
