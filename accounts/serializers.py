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


class ShopProfileSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = ShopProfile
        fields = "__all__"
