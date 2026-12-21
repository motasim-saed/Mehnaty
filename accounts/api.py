from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import PlatformSettings, ShopProfile, WorkerProfile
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

    def _is_worker_unlocked_for_request(self, request, worker_user):
        user = request.user
        if user.is_superuser or user.is_staff:
            return True
        if PlatformSettings.get_settings().is_free_mode_active:
            return True
        if user.has_unlocked_worker(worker_user):
            return True
        unlocked_ids = request.session.get("unlocked_worker_ids", [])
        return worker_user.pk in unlocked_ids

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        user = request.user
        if not self._employer_can_view_details(user, instance.user) or not self._is_worker_unlocked_for_request(request, instance.user):
            serializer = WorkerProfileLockedSerializer(instance, context=self.get_serializer_context())
            return Response(serializer.data)
        user.record_opened_profile(instance.user)
        serializer = WorkerProfileSerializer(instance, context=self.get_serializer_context())
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="unlock")
    def unlock_contact(self, request, *args, **kwargs):
        """خصم رصيد فتح الملف وعرض بيانات التواصل عند الضغط بـ POST مع حماية التكرار في الجلسة."""
        instance = self.get_object()
        user = request.user
        if not self._employer_can_view_details(user, instance.user):
            raise PermissionDenied("بيانات التواصل متاحة للمشتركين الموثقين فقط.")
        if not (user.is_superuser or user.is_staff):
            unlocked_ids = list(request.session.get("unlocked_worker_ids", []))
            if instance.user_id not in unlocked_ids:
                if not user.unlock_worker(instance.user):
                    raise PermissionDenied("لقد استنفدت رصيد فتح الملفات المتاح لك.")
                unlocked_ids.append(instance.user_id)
                request.session["unlocked_worker_ids"] = unlocked_ids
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
