from django.db import models
from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify


class Cart(models.Model):
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='carts_user')
    menu_item = models.ForeignKey('menu.MenuItem', on_delete=models.CASCADE, related_name='carts_menu_item', null=True)
    quantity = models.PositiveIntegerField(default=1)
    slug = models.SlugField(max_length=255, blank=True, null=True, unique=True)

    def total_price(self):
        if self.menu_item and self.menu_item.price:
            return self.quantity * self.menu_item.price
        return 0

    def __str__(self):
        if self.menu_item:
            return f"{self.menu_item.name} - {self.quantity} x {self.menu_item.price}"
        return f"Cart item {self.id} - {self.quantity}"

    def save(self, *args, **kwargs):
        if not self.slug:
            item_name = self.menu_item.name if self.menu_item else "cart"
            words = item_name.split()
            if len(words) <= 5:
                slug_base = item_name
            else:
                timestamp = timezone.now().strftime("%Y%m%d%H%M%S")
                slug_base = "-".join(words[:5]) + "-" + timestamp
            slug = slugify(slug_base)
            model_class = self.__class__
            counter = 1
            while model_class.objects.filter(slug=slug).exists():
                slug = f"{slugify(slug_base)}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    class Meta:
        verbose_name_plural = "Carts"
        db_table = "carts"
