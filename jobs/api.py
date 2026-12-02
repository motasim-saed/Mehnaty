from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated

from .models import Application, Job
from .serializers import ApplicationSerializer, JobSerializer
from .services import purge_expired_jobs


class JobViewSet(viewsets.ModelViewSet):
    serializer_class = JobSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        purge_expired_jobs()
        user = self.request.user
        if user.is_worker():
            return Job.objects.filter(status=Job.Status.OPEN)
        return Job.objects.filter(shop_owner=user)

    def perform_create(self, serializer):
        user = self.request.user
        if not user.is_shop_owner():
            raise PermissionDenied("فقط أصحاب المحلات يمكنهم نشر وظائف.")
        serializer.save(shop_owner=user)
