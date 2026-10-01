from django.contrib import admin

from .models import Application, Job


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("title", "shop_owner", "profession_required", "status", "created_at")
    list_filter = ("status", "profession_required")


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("job", "worker", "status", "created_at")
    list_filter = ("status",)
