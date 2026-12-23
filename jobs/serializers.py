from rest_framework import serializers

from .models import Application, Job


class JobSerializer(serializers.ModelSerializer):
    shop_name = serializers.CharField(source="shop_owner.shop_profile.shop_name", read_only=True)
    is_locked = serializers.SerializerMethodField()

    class Meta:
        model = Job
        fields = "__all__"
        read_only_fields = ["shop_owner", "status", "created_at", "updated_at", "expires_at", "max_applicants"]

    def get_is_locked(self, obj):
        return False


class JobLockedSerializer(serializers.ModelSerializer):
    """عرض العنوان فقط بدون أي تفاصيل لغير المشتركين أو المحجوبين بحد التوثيق."""
    is_locked = serializers.SerializerMethodField()
    lock_reason = serializers.SerializerMethodField()

    class Meta:
        model = Job
        fields = ["id", "title", "activity_role", "target_worker", "status", "created_at", "is_locked", "lock_reason"]

    def get_is_locked(self, obj):
        return True

    def get_lock_reason(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user and user.is_authenticated and user.is_blocked_by_verification_limit("job_open", obj):
            return "verification_required"
        return "subscription_required"


class ApplicationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Application
        fields = "__all__"
        read_only_fields = ["worker", "status", "created_at"]
