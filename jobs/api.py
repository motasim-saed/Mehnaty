import logging
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.permissions import can_view_shop_details

from .models import Application, Job
from .serializers import ApplicationSerializer, JobLockedSerializer, JobSerializer
from .views import _assign_job_derived_fields

logger = logging.getLogger(__name__)


class JobViewSet(viewsets.ModelViewSet):
    serializer_class = JobSerializer
    permission_classes = [IsAuthenticated]

    def _worker_can_view_details(self, user, job=None):
        return can_view_shop_details(user, job, action="job_open")

    def get_serializer_class(self):
        user = self.request.user
        if user.is_authenticated and user.is_worker() and not self._worker_can_view_details(user):
            return JobLockedSerializer
        return JobSerializer

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        user = request.user
        if user.is_worker():
            if not self._worker_can_view_details(user, instance):
                serializer = JobLockedSerializer(instance, context=self.get_serializer_context())
                return Response(serializer.data)
            if instance.shop_owner_id != user.pk:
                user.record_opened_job(instance)
        serializer = JobSerializer(instance, context=self.get_serializer_context())
        return Response(serializer.data)

    def get_queryset(self):
        user = self.request.user
        now = timezone.now()
        if self.action in ("update", "partial_update", "destroy"):
            return Job.objects.filter(shop_owner=user)
        if user.is_worker():
            return (
                Job.objects.filter(status=Job.Status.OPEN)
                .filter(Q(expires_at__isnull=True) | Q(expires_at__gte=now))
                .order_by("-created_at", "-pk")
            )
        return (
            Job.objects.filter(shop_owner=user)
            .exclude(status=Job.Status.EXPIRED)
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gte=now))
            .order_by("-created_at", "-pk")
        )

    def perform_create(self, serializer):
        user = self.request.user
        if not user.is_employer() and not user.is_staff and not user.is_superuser:
            raise PermissionDenied("فقط أصحاب المحلات والمؤسسات يمكنهم نشر وظائف.")
        if not user.can_post_job():
            if user.is_blocked_by_verification_limit("job_post"):
                raise PermissionDenied("تم إيقاف النشر حتى إكمال بياناتك وتوثيق حسابك.")
            raise PermissionDenied("لقد استنفدت رصيد نشر الوظائف — يرجى الاشتراك للمتابعة.")
        owner_shop = getattr(user, "shop_profile", None)
        owner_institution = getattr(user, "institution_profile", None)
        activity_role = serializer.validated_data.get("activity_role")
        if activity_role is not None:
            allowed_role_ids = set()
            if owner_shop is not None:
                allowed_role_ids |= set(owner_shop.get_activity_roles().values_list("pk", flat=True))
            if owner_institution is not None:
                allowed_role_ids |= set(owner_institution.get_activity_roles().values_list("pk", flat=True))
            if activity_role.pk not in allowed_role_ids:
                raise ValidationError(
                    {"activity_role": "التخصص/الوظيفة المختارة لا تنتمي إلى وظائف نشاطك أو مؤسستك."}
                )
        job = serializer.save(
            shop_owner=user,
            activity=None,
            profession_required=None,
            target_worker=Job.TargetWorker.PROFESSIONAL,
        )
        _assign_job_derived_fields(job, user)
        validity_days = user.get_job_ad_validity_days()
        job.expires_at = (
            timezone.now() + timedelta(days=validity_days) if validity_days > 0 else None
        )
        job.max_applicants = user.get_max_job_applicants()
        job.save(
            update_fields=[
                "activity",
                "city",
                "district",
                "profession_required",
                "target_worker",
                "expires_at",
                "max_applicants",
            ]
        )
        user.use_job_post_quota()
        try:
            from accounts.services.notifications import notify_matching_workers_for_job_async
            notify_matching_workers_for_job_async(job.pk)
        except Exception:
            logger.exception("فشل إرسال إشعارات الوظيفة %s للعمال المطابقين", job.pk)

    def perform_update(self, serializer):
        user = self.request.user
        if not user.is_employer() or serializer.instance.shop_owner_id != user.pk:
            raise PermissionDenied("غير مسموح بتعديل وظيفة لم تقم بإنشائها.")
        serializer.save()

    def perform_destroy(self, instance):
        user = self.request.user
        if not user.is_employer() or instance.shop_owner_id != user.pk:
            raise PermissionDenied("غير مسموح بحذف وظيفة لم تقم بإنشائها.")
        instance.status = Job.Status.EXPIRED
        instance.expired_at = timezone.now()
        instance.save(update_fields=["status", "expired_at"])
