import razorpay
from django.conf import settings
from django.core.mail import EmailMessage
from django.utils import timezone
from .models import Order, OrderStatus
from apps.cart.models import Cart


def initiate_razorpay_order(total_amount: float):
    """
    Creates a Razorpay order or returns a demo order ID if not configured.
    """
    is_razorpay_configured = (
        bool(settings.RAZORPAY_KEY_ID) and
        bool(settings.RAZORPAY_KEY_SECRET) and
        settings.RAZORPAY_KEY_SECRET not in ("", "your-razorpay-key-secret", "your_razorpay_secret")
    )

    if is_razorpay_configured:
        try:
            client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
            razorpay_order = client.order.create({
                "amount": int(total_amount * 100),
                "currency": "INR",
                "payment_capture": 1
            })
            return razorpay_order['id'], None
        except razorpay.errors.BadRequestError as rzp_err:
            if "Authentication failed" in str(rzp_err):
                if settings.DEBUG:
                    timestamp = timezone.now().strftime("%Y%m%d%H%M%S")
                    return f"order_demo_{timestamp}", None
                else:
                    return None, "Razorpay API authentication failed: Invalid RAZORPAY_KEY_SECRET in .env. Please configure your actual Razorpay Key Secret from your Razorpay Dashboard."
            else:
                return None, f"Razorpay error: {str(rzp_err)}"

    timestamp = timezone.now().strftime("%Y%m%d%H%M%S")
    return f"order_demo_{timestamp}", None


def create_orders_from_cart(user, cart_items, razorpay_order_id: str):
    """
    Creates individual Order records for each cart item.
    """
    created_orders = []
    for item in cart_items:
        order = Order.objects.create(
            user=user,
            dish=item.menu_item,
            quantity=item.quantity,
            total_price=item.total_price(),
            status=OrderStatus.PENDING,
            razorpay_order_id=razorpay_order_id
        )
        created_orders.append({
            "order_id": order.id,
            "dish": order.dish.name,
            "quantity": order.quantity,
            "slug": order.slug,
            "price": float(order.dish.price),
            "total_price": float(order.total_price),
            "ordered_date_time": order.created_at.strftime("%Y-%m-%d %H:%M:%S")
        })
    return created_orders


def verify_razorpay_payment(order_id: str, payment_id: str, signature: str):
    """
    Verifies payment signature with Razorpay if configured.
    """
    is_razorpay_configured = (
        bool(settings.RAZORPAY_KEY_ID) and
        bool(settings.RAZORPAY_KEY_SECRET) and
        settings.RAZORPAY_KEY_SECRET not in ("", "your-razorpay-key-secret", "your_razorpay_secret")
    )

    if is_razorpay_configured and not str(order_id).startswith("order_demo_"):
        client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
        try:
            client.utility.verify_payment_signature({
                'razorpay_order_id': order_id,
                'razorpay_payment_id': payment_id,
                'razorpay_signature': signature
            })
        except razorpay.errors.SignatureVerificationError:
            return False, "Signature verification failed."

        try:
            payment = client.payment.fetch(payment_id)
            if payment.get("status") != "captured":
                return False, f"Payment not captured yet (status: {payment.get('status')})."
        except Exception as p_err:
            return False, f"Payment verification error: {str(p_err)}"

    return True, None


def confirm_orders_and_clear_cart(user, order_id: str, payment_id: str, signature: str):
    """
    Updates orders to CONFIRMED, clears cart, and sends notification emails.
    """
    orders = Order.objects.filter(user=user, razorpay_order_id=order_id)
    if not orders.exists():
        return None, "No orders found for this Razorpay order ID."

    total_amount = 0
    order_details_text = ""

    for order in orders:
        order.status = OrderStatus.CONFIRMED
        order.razorpay_payment_id = payment_id
        order.razorpay_signature = signature
        order.save()

        total_amount += float(order.total_price)
        order_details_text += (
            f"- {order.dish.name} (Qty: {order.quantity}) — ₹{float(order.total_price)}\n"
        )

    Cart.objects.filter(user=user, is_deleted=False).update(is_deleted=True)

    subject_user = "Your Order Has Been Successfully Placed!"
    message_user = f"""
    Dear {user.username},

    Thank you for your order on Lett' uce Eat!

    Your payment has been successfully received and your order is now confirmed.

    ------------------------------------------------------------
    ORDER DETAILS
    {order_details_text}
    ------------------------------------------------------------
    Total Amount Paid: ₹{total_amount}
    Payment ID: {payment_id}
    Order Reference: {order_id}
    ------------------------------------------------------------

    Our team will begin processing your order shortly.

    Thank you for choosing Lett' uce Eat!
    """
    EmailMessage(
        subject_user,
        message_user,
        settings.EMAIL_HOST_USER,
        [user.email]
    ).send(fail_silently=True)

    admin_email = getattr(settings, "ADMIN_EMAIL", "")
    if admin_email:
        subject_admin = f"New Order Placed by {user.username}"
        message_admin = f"""
        Dear Admin,

        A new order has been successfully confirmed on Lett' uce Eat.

        ------------------------------------------------------------
        USER DETAILS
        Name: {user.username}
        Email: {user.email}
        ------------------------------------------------------------

        ORDER DETAILS
        {order_details_text}
        ------------------------------------------------------------
        Total Amount Paid: ₹{total_amount}
        Razorpay Order ID: {order_id}
        Razorpay Payment ID: {payment_id}
        ------------------------------------------------------------

        Please review the order and continue with the processing workflow.

        Regards,
        Lett' uce Eat System Notification
        """
        EmailMessage(
            subject_admin,
            message_admin,
            settings.EMAIL_HOST_USER,
            [admin_email]
        ).send(fail_silently=True)

    return orders, None


def get_active_orders_for_user(user):
    """
    Returns active orders (CONFIRMED, OUT_FOR_DELIVERY) for user.
    """
    return Order.objects.filter(
        is_deleted=False,
        user=user,
        status__in=[OrderStatus.CONFIRMED, OrderStatus.OUT_FOR_DELIVERY]
    ).order_by('-created_at')


def get_past_orders_for_user(user):
    """
    Returns delivered past orders for user.
    """
    return Order.objects.filter(
        is_deleted=False,
        user=user,
        status=OrderStatus.DELIVERED
    ).order_by('-created_at')
