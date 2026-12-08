from django.core.management.base import BaseCommand

from accounts.models import Specialization, convert_specialization_to_skill

# # خريطة افتراضية للمهارات/الأدوار التي أُدرجت خطأً كتخصصات -> التخصصات الأكاديمية التي تنتمي إليها
# DEFAULT_SKILL_TO_SPECIALIZATIONS = {
#     "استاذ ابتدائي": ["تربية إسلامية", "لغة عربية", "رياضيات", "إجتماعيات"],
#     "أستاذ ابتدائي": ["تربية إسلامية", "لغة عربية", "رياضيات", "إجتماعيات"],
#     "تدريس إعدادي": ["تربية إسلامية", "لغة عربية", "رياضيات", "فيزياء", "كيمياء", "احياء", "لغة إنجليزية", "إجتماعيات"],
#     "تدريس ثانوية": ["تربية إسلامية", "لغة عربية", "رياضيات", "فيزياء", "كيمياء", "احياء", "لغة إنجليزية", "إجتماعيات"],
#     "خدمة عملاء": ["إدارة اعمال", "إدارة عامة", "تسويق"],
#     "غرفة عمليات": ["تمريض", "التخدير والعناية المركزة", "جراحة عامة"],
#     "كاشير محاسب": ["محاسبة", "محاسبة مصرفية"],
#     "محاسب": ["محاسبة", "محاسبة مصرفية"],
# }


class Command(BaseCommand):
    help = "فصل المهارات المدرجة خطأً كتخصصات وتحويلها إلى مهارات تنتمي للتخصصات الأكاديمية المناسبة."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="عرض التغييرات المتوقعة فقط دون تعديل قاعدة البيانات.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        converted = 0

        for skill_spec_name, target_names in DEFAULT_SKILL_TO_SPECIALIZATIONS.items():
            spec = Specialization.objects.filter(name__iexact=skill_spec_name).first()
            if not spec:
                continue

            targets = list(
                Specialization.objects.filter(name__in=target_names).exclude(pk=spec.pk)
            )
            if not targets:
                self.stdout.write(
                    self.style.WARNING(
                        f"تخطي «{spec.name}»: لم يُعثر على أي من التخصصات الهدف ({', '.join(target_names)})."
                    )
                )
                continue

            target_labels = "، ".join(t.name for t in targets)
            if dry_run:
                self.stdout.write(
                    f"[معاينة] سيتم فصل «{spec.name}» وتحويله إلى مهارة تابعة لـ: {target_labels}"
                )
            else:
                convert_specialization_to_skill(spec, targets)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"تم فصل «{skill_spec_name}» وتحويله إلى مهارة تابعة لـ: {target_labels}"
                    )
                )
            converted += 1

        if converted == 0:
            self.stdout.write("لا توجد مهارات مصنفة كتخصصات ضمن القائمة الافتراضية.")

