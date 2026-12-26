from django.db import models
from django.contrib.auth.models import AbstractUser
from common.validators import PHONE_REGEX_VALIDATOR


class States(models.TextChoices):
    ALL = '', 'All'
    ANDHRA_PRADESH = "andhrapradesh", "Andhra Pradesh"
    ARUNACHAL_PRADESH = "arunachalpradesh", "Arunachal Pradesh"
    ASSAM = "assam", "Assam"
    BIHAR = "bihar", "Bihar"
    CHANDIGARH = "chandigarh", "Chandigarh"
    CHHATTISGARH = "chhattisgarh", "Chhattisgarh"
    DADRA_AND_NAGAR_HAVELI = "dadraandnagarhaveli", "Dadra and Nagar Haveli"
    DAMAN_AND_DIU = "damananddiu", "Daman and Diu"
    DELHI = "delhi", "Delhi"
    GOA = "goa", "Goa"
    GUJARAT = "gujarat", "Gujarat"
    HARYANA = "haryana", "Haryana"
    HIMACHAL_PRADESH = "himachalpradesh", "Himachal Pradesh"
    JAMMU_AND_KASHMIR = "jammuandkashmir", "Jammu and Kashmir"
    JHARKHAND = "jharkhand", "Jharkhand"
    KARNATAKA = "karnataka", "Karnataka"
    KERALA = "kerala", "Kerala"
    MADHYA_PRADESH = "madhyapradesh", "Madhya Pradesh"
    MAHARASHTRA = "maharashtra", "Maharashtra"
    MANIPUR = "manipur", "Manipur"
    MEGHALAYA = "meghalaya", "Meghalaya"
    MIZORAM = "mizoram", "Mizoram"
    NAGALAND = "nagaland", "Nagaland"
    ODISHA = "odisha", "Odisha"
    PUDUCHERRY = "puducherry", "Puducherry"
    PUNJAB = "punjab", "Punjab"
    RAJASTHAN = "rajasthan", "Rajasthan"
    SIKKIM = "sikkim", "Sikkim"
    TAMIL_NADU = "tamilnadu", "Tamil Nadu"
    TELANGANA = "telangana", "Telangana"
    TRIPURA = "tripura", "Tripura"
    UTTAR_PRADESH = "uttarpradesh", "Uttar Pradesh"
    UTTARAKHAND = "uttarakhand", "Uttarakhand"
    WEST_BENGAL = "westbengal", "West Bengal"


class CustomUser(AbstractUser):
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    profile_picture = models.ImageField(upload_to='profile_pics/', null=True, blank=True)
    about = models.TextField(null=True, blank=True)
    phone = models.CharField(max_length=16, unique=True, validators=[PHONE_REGEX_VALIDATOR], null=True, blank=True)
    address = models.TextField(null=True, blank=True)
    city = models.CharField(max_length=255, null=True, blank=True)
    state = models.CharField(max_length=255, choices=States.choices, default=States.ALL, null=True, blank=True)
    country = models.CharField(max_length=255, null=True, blank=True)
    zip_code = models.CharField(max_length=20, null=True, blank=True)

    class Meta:
        verbose_name_plural = "Users"
        db_table = "users"

    def __str__(self):
        return self.username
