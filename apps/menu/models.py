from django.db import models
from django.utils import timezone
from django.utils.text import slugify


class Cuisines(models.TextChoices):
    ALL = '', 'All'
    ITALIAN = "italian", "Italian"
    CHINESE = "chinese", "Chinese"
    NORTH_INDIAN = "northindian", "North Indian"
    SOUTH_INDIAN = "southindian", "South Indian"
    MEXICAN = "mexican", "Mexican"
    THAI = "thai", "Thai"
    JAPANESE = "japanese", "Japanese"
    CONTINENTAL = "continental", "Continental"
    AMERICAN = "american", "American"
    FRENCH = "french", "French"
    KOREAN = "korean", "Korean"
    VIETNAMESE = "vietnamese", "Vietnamese"
    BENGALI = "bengali", "Bengali"
    KERALA = "kerala", "Kerala"
    RAJASTHANI = "rajasthani", "Rajasthani"
    PUNJABI = "punjabi", "Punjabi"
    GUJARATI = "gujarati", "Gujarati"
    MAHARASHTRIAN = "maharashtrian", "Maharashtrian"


class DietType(models.TextChoices):
    ALL = '', 'All'
    VEG = "veg", "Veg"
    NON_VEG = "nonveg", "Non-Veg"
    VEGAN = "vegan", "Vegan"
    JAIN = "jain", "Jain"


class Badge(models.Model):
    name = models.CharField(max_length=255, unique=True)
    description = models.TextField(blank=True, null=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name_plural = "Badges"
        db_table = "main_badge"


class MenuItem(models.Model):
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    image = models.ImageField(upload_to='menu_items/', blank=False, null=False)
    name = models.CharField(max_length=255, null=False, blank=False)
    price = models.DecimalField(max_digits=6, decimal_places=2, null=False, blank=False)
    is_available = models.BooleanField(default=True)
    cuisine = models.CharField(max_length=255, choices=Cuisines.choices, default=Cuisines.ALL)
    diet_type = models.CharField(max_length=255, choices=DietType.choices, default=DietType.ALL)
    badges = models.ManyToManyField(Badge, default=None, related_name='menu_items', blank=True)
    slug = models.SlugField(max_length=255, blank=True, null=True, unique=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            words = self.name.split()
            if len(words) <= 5:
                slug_base = self.name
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
        verbose_name_plural = "Menu items"
        db_table = "menuitems"

    def __str__(self):
        return self.name
