"""أرشفة إعلانات الوظائف المنتهية الصلاحية وأرشفة طلبات التوظيف المباشرة المنتهية."""

from django.core.management.base import BaseCommand

from jobs.services import purge_expired_jobs, purge_expired_seek_requests


class Command(BaseCommand):
    help = "أرشفة إعلانات الوظائف المنتهية الصلاحية (EXPIRED) وأرشفة طلبات التوظيف المباشرة المنتهية دون حذفها"

    def handle(self, *args, **options):
        archived = purge_expired_jobs()
        seek_updated = purge_expired_seek_requests()

        self.stdout.write(
            self.style.SUCCESS(
                f"تمت أرشفة {archived} إعلان منتهٍ وأرشفة {seek_updated} طلب توظيف منتهٍ."
            )
        )
