from django.db import migrations


def seed_unlock_quotas(apps, schema_editor):
    PlatformSettings = apps.get_model("accounts", "PlatformSettings")
    User = apps.get_model("accounts", "User")

    settings_obj = PlatformSettings.objects.first()
    default_unlocks = settings_obj.default_free_applicant_unlocks if settings_obj else 5

    User.objects.filter(
        role__in=["shop_owner", "institution"],
        free_unlocks_quota=0,
    ).update(free_unlocks_quota=default_unlocks)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0044_platformsettings_default_job_ad_validity_days_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_unlock_quotas, migrations.RunPython.noop),
    ]
