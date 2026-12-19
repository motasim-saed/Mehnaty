from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import ShopProfile, WorkerProfile
from .serializers import (
    ShopProfileLockedSerializer,
    ShopProfileSerializer,
    WorkerProfileLockedSerializer,
    WorkerProfileSerializer,
)


class WorkerListAPI(viewsets.ReadOnlyModelViewSet):
    """صاحب المحل والمؤسسة يرى الكوادر — التفاصيل للمشتركين فقط، والعنوان فقط لغير المشتركين/المحجوبين."""

    serializer_class = WorkerProfileSerializer
    permission_classes = [IsAuthenticated]

    def _employer_can_view_details(self, user, worker_user=None):
        if user.is_superuser or user.is_staff:
            return True
        if user.is_action_blocked_by_verification():
            return False
        if user.is_blocked_by_verification_limit("profile_open", worker_user):
            return False
        if not user.has_full_directory_access():
            return False
        return True

    def get_serializer_class(self):
        user = self.request.user
        if user.is_authenticated and not self._employer_can_view_details(user):
            return WorkerProfileLockedSerializer
        return WorkerProfileSerializer

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        user = request.user
        if not self._employer_can_view_details(user, instance.user):
            serializer = WorkerProfileLockedSerializer(instance, context=self.get_serializer_context())
            return Response(serializer.data)
        if not (user.is_superuser or user.is_staff):
            if user.is_action_blocked_by_verification() or not user.unlock_worker(instance.user):
                serializer = WorkerProfileLockedSerializer(instance, context=self.get_serializer_context())
                return Response(serializer.data)
        user.record_opened_profile(instance.user)
        serializer = WorkerProfileSerializer(instance, context=self.get_serializer_context())
        return Response(serializer.data)

    def get_queryset(self):
        if not (self.request.user.is_employer() or self.request.user.is_staff or self.request.user.is_superuser):
            raise PermissionDenied("هذه القائمة لأصحاب المحلات والمؤسسات فقط.")
        return WorkerProfile.objects.select_related("user", "profession", "spec_main").all()


class ShopListAPI(viewsets.ReadOnlyModelViewSet):
    """العامل فقط يرى المحلات — التفاصيل للمشتركين فقط أو في الوضع المجاني، والعنوان فقط لغير المشتركين/المحجوبين."""

    serializer_class = ShopProfileSerializer
    permission_classes = [IsAuthenticated]

    def _worker_can_view_details(self, user, shop_user=None):
        if user.is_superuser or user.is_staff:
            return True
        if user.is_action_blocked_by_verification():
            return False
        if user.is_blocked_by_verification_limit("profile_open", shop_user):
            return False
        return user.has_job_application_quota()

    def get_serializer_class(self):
        user = self.request.user
        if user.is_authenticated and not self._worker_can_view_details(user):
            return ShopProfileLockedSerializer
        return ShopProfileSerializer

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        user = request.user
        if not self._worker_can_view_details(user, instance.user):
            serializer = ShopProfileLockedSerializer(instance, context=self.get_serializer_context())
            return Response(serializer.data)
        user.record_opened_profile(instance.user)
        serializer = ShopProfileSerializer(instance, context=self.get_serializer_context())
        return Response(serializer.data)

    def get_queryset(self):
        if self.request.user.role != "worker":
            raise PermissionDenied("هذه القائمة للعمال فقط.")
        return ShopProfile.objects.select_related("user", "activity").all()
