from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import ShopProfile, User, WorkerProfile


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "role", "city", "is_staff")
    list_filter = ("role", "city")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("بيانات مهنتي", {"fields": ("role", "phone", "city")}),
    )


@admin.register(WorkerProfile)
class WorkerProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "profession", "experience_years", "is_available")
    list_filter = ("profession", "is_available")


@admin.register(ShopProfile)
class ShopProfileAdmin(admin.ModelAdmin):
    list_display = ("shop_name", "user", "activity_type")
