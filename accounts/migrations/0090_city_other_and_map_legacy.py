from django.db import migrations

from accounts.cities import OTHER_CITY, map_city_to_governorate


def add_other_city_and_map_legacy(apps, schema_editor):
    City = apps.get_model("accounts", "City")
    city, _ = City.objects.get_or_create(name=OTHER_CITY, defaults={"is_active": True})
    if not city.is_active:
        city.is_active = True
        city.save(update_fields=["is_active"])

    User = apps.get_model("accounts", "User")
    Job = apps.get_model("jobs", "Job")
    DirectJobSeekRequest = apps.get_model("jobs", "DirectJobSeekRequest")

    for model in (User, Job, DirectJobSeekRequest):
        for old_value in model.objects.exclude(city="").values_list("city", flat=True).distinct():
            mapped = map_city_to_governorate(old_value)
            if mapped and mapped != old_value:
                model.objects.filter(city=old_value).update(city=mapped)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0089_seed_yemen_governorates"),
    ]

    operations = [
        migrations.RunPython(add_other_city_and_map_legacy, migrations.RunPython.noop),
    ]
