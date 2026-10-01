from rest_framework import serializers

from .models import Application, Job


class JobSerializer(serializers.ModelSerializer):
    shop_name = serializers.CharField(source="shop_owner.shop_profile.shop_name", read_only=True)

    class Meta:
        model = Job
        fields = "__all__"
        read_only_fields = ["shop_owner", "status", "created_at", "updated_at"]


class ApplicationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Application
        fields = "__all__"
        read_only_fields = ["worker", "status", "created_at"]
