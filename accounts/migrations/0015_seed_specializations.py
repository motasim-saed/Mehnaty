# Seed التخصصات الأكاديمية والعلمية — تدخلها الإدارة لاحقاً من اللوحة، وهذه القائمة الابتدائية.

from django.db import migrations


SPECIALIZATIONS = [
    ("medicine", "طب بشري", "🩺"),
    ("dentistry", "طب أسنان", "🦷"),
    ("pharmacy", "صيدلة", "💊"),
    ("nursing", "تمريض", "💉"),
    ("labs", "مختبرات طبية", "🔬"),
    ("civil_eng", "هندسة مدنية", "🏗️"),
    ("arch_eng", "هندسة معمارية", "📐"),
    ("elec_eng", "هندسة كهربائية", "⚡"),
    ("mech_eng", "هندسة ميكانيكية", "⚙️"),
    ("cs", "علوم حاسوب", "💻"),
    ("it", "تقنية معلومات", "🌐"),
    ("accounting", "محاسبة", "📊"),
    ("business", "إدارة أعمال", "💼"),
    ("law", "قانون وشريعة", "⚖️"),
    ("education", "تربية وتعليم", "📚"),
    ("english", "لغة إنجليزية", "🔤"),
    ("media", "إعلام وصحافة", "🎙️"),
    ("other", "تخصص آخر", "🎓"),
]


def seed_specs(apps, schema_editor):
    Specialization = apps.get_model("accounts", "Specialization")
    for code, name, icon in SPECIALIZATIONS:
        Specialization.objects.get_or_create(code=code, defaults={"name": name, "icon": icon})


def unseed_specs(apps, schema_editor):
    Specialization = apps.get_model("accounts", "Specialization")
    Specialization.objects.filter(code__in=[c for c, _, _ in SPECIALIZATIONS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0014_specialization_remove_workerprofile_has_tools_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_specs, unseed_specs),
    ]
