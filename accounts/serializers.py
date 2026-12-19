from rest_framework import serializers

from .models import ShopProfile, User, WorkerProfile


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "email", "role", "phone", "city", "date_joined"]
        read_only_fields = ["role", "date_joined"]


class WorkerProfileSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = WorkerProfile
        # إخفاء بيانات التوثيق الحساسة — لا تظهر أبداً في الـ API
        exclude = ["national_id", "id_image"]


class WorkerProfileLockedSerializer(serializers.ModelSerializer):
    """عرض العنوان فقط بدون أي تفاصيل لغير المشتركين أو المحجوبين بحد التوثيق."""
    title = serializers.SerializerMethodField()
    is_locked = serializers.SerializerMethodField()
    lock_reason = serializers.SerializerMethodField()

    class Meta:
        model = WorkerProfile
        fields = ["id", "worker_type", "title", "is_locked", "lock_reason"]

    def get_title(self, obj):
        if obj.worker_type == WorkerProfile.WorkerType.ACADEMIC:
            if obj.spec_main_id and obj.spec_main:
                return f"أكاديمي — {obj.spec_main.name}"
            return "أكاديمي"
        if obj.profession_id and obj.profession:
            return f"مهني — {obj.profession.name}"
        return "مهني"

    def get_is_locked(self, obj):
        return True

    def get_lock_reason(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user and user.is_authenticated and user.is_blocked_by_verification_limit("profile_open", obj.user):
            return "verification_required"
        return "subscription_required"


class ShopProfileSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = ShopProfile
        fields = [
            "id",
            "user",
            "shop_name",
            "activity",
            "activity_type",
            "address",
            "latitude",
            "longitude",
            "description",
            "notes",
            "shop_image",
        ]


class ShopProfileLockedSerializer(serializers.ModelSerializer):
    """عرض عنوان المحل فقط بدون أي تفاصيل لغير المشتركين أو المحجوبين بحد التوثيق."""
    is_locked = serializers.SerializerMethodField()
    lock_reason = serializers.SerializerMethodField()

    class Meta:
        model = ShopProfile
        fields = ["id", "shop_name", "activity", "is_locked", "lock_reason"]

    def get_is_locked(self, obj):
        return True

    def get_lock_reason(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user and user.is_authenticated and user.is_blocked_by_verification_limit("profile_open", obj.user):
            return "verification_required"
        return "subscription_required"
