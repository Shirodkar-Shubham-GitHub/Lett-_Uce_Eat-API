from django.db import models
from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify


class OrderStatus(models.TextChoices):
    PENDING = 'pending', 'Pending'
    CONFIRMED = 'confirmed', 'Confirmed'
    OUT_FOR_DELIVERY = 'out_for_delivery', 'Out For Delivery'
    DELIVERED = 'delivered', 'Delivered'
    CANCELLED = 'cancelled', 'Cancelled'


class Order(models.Model):
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='orders_user', null=True)
    dish = models.ForeignKey('menu.MenuItem', on_delete=models.CASCADE, related_name='orders_dish', null=True)
    quantity = models.PositiveIntegerField(default=1, null=True, blank=True)
    total_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=255, choices=OrderStatus.choices, default=OrderStatus.PENDING, null=True, blank=True)
    slug = models.SlugField(max_length=255, blank=True, null=True, unique=True)

    razorpay_order_id = models.CharField(max_length=255, null=True, blank=True)
    razorpay_payment_id = models.CharField(max_length=255, null=True, blank=True)
    razorpay_signature = models.CharField(max_length=255, null=True, blank=True)

    def calculate_total_price(self):
        if self.dish and self.dish.price and self.quantity:
            return self.quantity * self.dish.price
        return self.total_price or 0

    def __str__(self):
        if self.dish:
            return f"Order {self.id} - {self.dish.name}"
        return f"Order {self.id} - No dish assigned"

    def save(self, *args, **kwargs):
        if not self.slug:
            dish_name = self.dish.name if self.dish else "order"
            words = dish_name.split()
            if len(words) <= 5:
                slug_base = dish_name
            else:
                timestamp = timezone.now().strftime("%Y%m%d%H%M%S")
                slug_base = "-".join(words[:5]) + "-" + timestamp + "order"
            slug = slugify(slug_base)
            model_class = self.__class__
            counter = 1
            while model_class.objects.filter(slug=slug).exists():
                slug = f"{slugify(slug_base)}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    class Meta:
        verbose_name_plural = "Orders"
        db_table = "orders"


class PastOrder(models.Model):
    order = models.OneToOneField(Order, on_delete=models.CASCADE)
    status = models.CharField(
        max_length=50, choices=[('Delivered', 'Delivered'), ('Cancelled', 'Cancelled')],
        default='Delivered'
    )
    delivery_date = models.DateField()
    cancelled_reason = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"Past Order {self.order.id} - {self.status}"

    class Meta:
        verbose_name_plural = "Past Orders"
        db_table = "past_orders"
