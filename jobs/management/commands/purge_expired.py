"""أرشفة إعلانات الوظائف المنتهية الصلاحية وحذف طلبات التوظيف المباشرة المنتهية."""

from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import PlatformSettings
from jobs.models import DirectJobSeekRequest
from jobs.services import purge_expired_jobs


class Command(BaseCommand):
    help = "أرشفة إعلانات الوظائف المنتهية الصلاحية (EXPIRED) وحذف طلبات التوظيف المباشرة المنتهية"

    def handle(self, *args, **options):
        now = timezone.now()
        archived = purge_expired_jobs()

        deleted = 0
        if PlatformSettings.get_settings().direct_seek_auto_delete:
            deleted, _ = DirectJobSeekRequest.objects.filter(
                expires_at__isnull=False,
                expires_at__lt=now,
            ).delete()

        self.stdout.write(
            self.style.SUCCESS(
                f"تمت أرشفة {archived} إعلان منتهٍ وحذف {deleted} طلب توظيف منتهٍ."
            )
        )
