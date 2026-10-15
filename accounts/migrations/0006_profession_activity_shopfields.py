# Generated manually: Profession + ShopActivity + new ShopProfile fields + seed data.

from django.db import migrations, models


PROFESSIONS = [
    ("plumber", "سباك", "🛠️"),
    ("electrician", "كهربائي", "⚡"),
    ("carpenter", "نجار", "🪚"),
    ("blacksmith", "حداد / لحّام", "🔥"),
    ("builder", "بنّاء / مبلّط", "🧱"),
    ("painter", "دهّان", "🎨"),
    ("mechanic", "ميكانيكي", "🔩"),
    ("ac_tech", "فني تبريد وتكييف", "❄️"),
    ("phone_tech", "فني جوالات", "📱"),
    ("driver", "سائق", "🚗"),
    ("tailor", "خياط", "🧵"),
    ("barber", "حلاق", "💈"),
    ("cook", "طباخ", "🍳"),
    ("cleaner", "عامل نظافة", "🧹"),
    ("loader", "عامل تحميل وتنزيل", "📦"),
    ("other", "مهنة أخرى", "🛠️"),
]

ACTIVITIES = [
    "ورشة صيانة",
    "محل تجاري",
    "بقالة",
    "مطعم وكافتيريا",
    "صالون حلاقة",
    "مغسلة سيارات",
    "مخبز وحلويات",
    "صيدلية",
    "محل جوالات",
    "معرض أثاث ومفروشات",
]


def seed_data(apps, schema_editor):
    Profession = apps.get_model("accounts", "Profession")
    ShopActivity = apps.get_model("accounts", "ShopActivity")
    for code, name, icon in PROFESSIONS:
        Profession.objects.get_or_create(code=code, defaults={"name": name, "icon": icon})
    for name in ACTIVITIES:
        ShopActivity.objects.get_or_create(name=name)


def unseed_data(apps, schema_editor):
    Profession = apps.get_model("accounts", "Profession")
    ShopActivity = apps.get_model("accounts", "ShopActivity")
    Profession.objects.filter(code__in=[c for c, _, _ in PROFESSIONS]).delete()
    ShopActivity.objects.filter(name__in=ACTIVITIES).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_remove_workerprofile_profile_photo_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="Profession",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(blank=True, max_length=30, unique=True, verbose_name="الرمز (للتوافق)")),
                ("name", models.CharField(max_length=100, unique=True, verbose_name="اسم المهنة")),
                ("icon", models.CharField(blank=True, default="", max_length=10, verbose_name="أيقونة")),
                ("is_active", models.BooleanField(db_index=True, default=True, verbose_name="مفعّلة")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "ordering": ["name"],
                "verbose_name": "مهنة",
                "verbose_name_plural": "المهن والحرف",
            },
        ),
        migrations.CreateModel(
            name="ShopActivity",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=150, unique=True, verbose_name="اسم النشاط")),
                ("is_active", models.BooleanField(db_index=True, default=True, verbose_name="مفعّل")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "ordering": ["name"],
                "verbose_name": "نشاط تجاري",
                "verbose_name_plural": "الأنشطة التجارية",
            },
        ),
        migrations.AlterField(
            model_name="shopprofile",
            name="activity_type",
            field=models.CharField(blank=True, max_length=150, verbose_name="نوع النشاط التجاري (نص)"),
        ),
        migrations.AddField(
            model_name="shopprofile",
            name="activity",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=models.SET_NULL,
                related_name="shops", to="accounts.shopactivity",
                verbose_name="نوع النشاط التجاري",
            ),
        ),
        migrations.AddField(
            model_name="shopprofile",
            name="latitude",
            field=models.FloatField(blank=True, null=True, verbose_name="خط العرض"),
        ),
        migrations.AddField(
            model_name="shopprofile",
            name="longitude",
            field=models.FloatField(blank=True, null=True, verbose_name="خط الطول"),
        ),
        migrations.AddField(
            model_name="shopprofile",
            name="id_image",
            field=models.ImageField(blank=True, upload_to="shop_ids/", verbose_name="صورة البطاقة الشخصية"),
        ),
        migrations.AddField(
            model_name="shopprofile",
            name="shop_image",
            field=models.ImageField(blank=True, upload_to="shop_photos/", verbose_name="صورة المحل"),
        ),
        migrations.AddField(
            model_name="shopprofile",
            name="commercial_reg_no",
            field=models.CharField(blank=True, max_length=50, verbose_name="رقم السجل التجاري (إن وجد)"),
        ),
        migrations.RunPython(seed_data, unseed_data),
    ]
