from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated

from .models import ShopProfile, WorkerProfile
from .serializers import ShopProfileSerializer, WorkerProfileSerializer


class WorkerListAPI(viewsets.ReadOnlyModelViewSet):
    """صاحب المحل فقط يرى العمال."""

    serializer_class = WorkerProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        if self.request.user.role != "shop_owner":
            raise PermissionDenied("هذه القائمة لأصحاب المحلات فقط.")
        return WorkerProfile.objects.select_related("user").all()


class ShopListAPI(viewsets.ReadOnlyModelViewSet):
    """العامل فقط يرى المحلات."""

    serializer_class = ShopProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        if self.request.user.role != "worker":
            raise PermissionDenied("هذه القائمة للعمال فقط.")
        return ShopProfile.objects.select_related("user").all()
