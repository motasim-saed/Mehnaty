from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated

from .models import Application, Job
from .serializers import ApplicationSerializer, JobSerializer


class JobViewSet(viewsets.ModelViewSet):
    serializer_class = JobSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.is_worker():
            return Job.objects.filter(status=Job.Status.OPEN)
        return Job.objects.filter(shop_owner=user)

    def perform_create(self, request=None, *args, **kwargs):
        user = self.request.user
        if not user.is_shop_owner():
            raise PermissionDenied("فقط أصحاب المحلات يمكنهم نشر وظائف.")
        kwargs_serializer = self.get_serializer(data=self.request.data)
        kwargs_serializer.is_valid(raise_exception=True)
        kwargs_serializer.save(shop_owner=user)
