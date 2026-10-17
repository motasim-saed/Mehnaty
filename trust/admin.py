from django.contrib import admin
from django.utils.html import format_html

from .models import Review


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("from_user_link", "to_user_link", "stars_rating", "comment_preview", "job", "created_at")
    list_filter = ("rating", "created_at")
    search_fields = (
        "from_user__username",
        "from_user__full_name",
        "to_user__username",
        "to_user__full_name",
        "comment",
        "job__title",
    )
    raw_id_fields = ("from_user", "to_user", "job")

    @admin.display(description="مُقدّم التقييم")
    def from_user_link(self, obj):
        return f"{obj.from_user.display_name} (@{obj.from_user.username})"

    @admin.display(description="المُستلِم للتقييم")
    def to_user_link(self, obj):
        return f"{obj.to_user.display_name} (@{obj.to_user.username})"

    @admin.display(description="التقييم")
    def stars_rating(self, obj):
        stars = "" * obj.rating
        return format_html('<span title="{}/5">{} ({})</span>', obj.rating, stars, obj.rating)

    @admin.display(description="نص التعليق")
    def comment_preview(self, obj):
        if not obj.comment:
            return "-"
        return obj.comment[:60] + ("..." if len(obj.comment) > 60 else "")
