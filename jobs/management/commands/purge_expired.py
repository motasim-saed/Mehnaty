"""حذف طلبات التوظيف المباشرة المنتهية وإغلاق إعلانات الوظائف المنتهية."""

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import PlatformSettings
from jobs.models import DirectJobSeekRequest, Job


class Command(BaseCommand):
    help = "حذف الطلبات المنتهية وإغلاق إعلانات الوظائف التي انتهت مدة صلاحيتها"

    def handle(self, *args, **options):
        now = timezone.now()
        closed = Job.objects.filter(
            expires_at__isnull=False,
            expires_at__lt=now,
            status__in=[Job.Status.OPEN, Job.Status.SUSPENDED],
        ).update(status=Job.Status.CLOSED)

        deleted = 0
        if PlatformSettings.get_settings().direct_seek_auto_delete:
            deleted, _ = DirectJobSeekRequest.objects.filter(
                expires_at__isnull=False,
                expires_at__lt=now,
            ).delete()

        self.stdout.write(
            self.style.SUCCESS(
                f"تم إغلاق {closed} إعلان منتهٍ وحذف {deleted} طلب توظيف منتهٍ."
            )
        )
