from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """مستخدم مخصص بنوعين فقط: عامل / صاحب محل"""

    class Roles(models.TextChoices):
        WORKER = "worker", "عامل / صاحب مهنة"
        SHOP_OWNER = "shop_owner", "صاحب محل"

    role = models.CharField(max_length=20, choices=Roles.choices, verbose_name="نوع الحساب")
    phone = models.CharField(max_length=20, blank=True, verbose_name="رقم الهاتف")
    city = models.CharField(max_length=100, blank=True, verbose_name="المدينة")

    def is_worker(self):
        return self.role == self.Roles.WORKER

    def is_shop_owner(self):
        return self.role == self.Roles.SHOP_OWNER

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"


class WorkerProfile(models.Model):
    """بروفايل العامل - يظهر لأصحاب المحلات فقط"""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="worker_profile")
    profession = models.CharField(max_length=100, verbose_name="المهنة")
    experience_years = models.PositiveIntegerField(default=0, verbose_name="سنوات الخبرة")
    bio = models.TextField(blank=True, verbose_name="نبذة تعريفية")
    daily_rate = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, verbose_name="الأجر اليومي")
    is_available = models.BooleanField(default=True, verbose_name="متاح للعمل")

    def __str__(self):
        return f"{self.user.username} - {self.profession}"


class ShopProfile(models.Model):
    """بروفايل المحل - يظهر للعمال فقط"""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="shop_profile")
    shop_name = models.CharField(max_length=150, verbose_name="اسم المحل")
    activity_type = models.CharField(max_length=150, verbose_name="نوع النشاط التجاري")
    address = models.CharField(max_length=255, blank=True, verbose_name="العنوان")
    description = models.TextField(blank=True, verbose_name="وصف المحل")

    def __str__(self):
        return self.shop_name
