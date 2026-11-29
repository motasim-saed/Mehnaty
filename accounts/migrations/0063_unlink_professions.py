# Generated migration — إلغاء ربط المهن ببعضها

from django.db import migrations


def clear_related_professions(apps, schema_editor):
    """حذف جميع الروابط المحفوظة بين المهن وإلغاء تفعيل 'أي عمل'."""
    Profession = apps.get_model("accounts", "Profession")
    through = Profession.related_professions.through
    through.objects.all().delete()
    Profession.objects.all().update(is_any_job=False)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0062_workerprofile_skill_answers'),
    ]

    operations = [
        migrations.RunPython(clear_related_professions, migrations.RunPython.noop),
    ]
