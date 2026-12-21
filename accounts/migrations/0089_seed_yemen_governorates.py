from django.db import migrations

YEMEN_GOVERNORATES = [
    "أمانة العاصمة",
    "صنعاء",
    "عدن",
    "تعز",
    "الحديدة",
    "حضرموت",
    "حجة",
    "إب",
    "ذمار",
    "المحويت",
    "صعدة",
    "عمران",
    "البيضاء",
    "مأرب",
    "الجوف",
    "شبوة",
    "لحج",
    "أبين",
    "الضالع",
    "ريمة",
    "سقطرى",
    "المهرة",
]


def seed_governorates(apps, schema_editor):
    City = apps.get_model("accounts", "City")
    City.objects.exclude(name__in=YEMEN_GOVERNORATES).delete()
    for name in YEMEN_GOVERNORATES:
        City.objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0088_seed_cities_from_existing"),
    ]

    operations = [
        migrations.RunPython(seed_governorates, migrations.RunPython.noop),
    ]
