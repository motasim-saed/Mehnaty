from django.db import migrations


def seed_sources(apps, schema_editor):
    PlatformDiscoverySource = apps.get_model("accounts", "PlatformDiscoverySource")
    User = apps.get_model("accounts", "User")
    WorkerProfile = apps.get_model("accounts", "WorkerProfile")

    sources_data = [
        {"name": "وسائل التواصل الاجتماعي", "icon": "📱", "order": 1, "code_match": "social"},
        {"name": "صديق / قريب", "icon": "👥", "order": 2, "code_match": "friend"},
        {"name": "إعلان ممول / عابر", "icon": "📢", "order": 3, "code_match": "passing_ad"},
        {"name": "بحث في جوجل", "icon": "🔍", "order": 4, "code_match": "google"},
        {"name": "صاحب محل رشّحني", "icon": "🏪", "order": 5, "code_match": "shop_referral"},
        {"name": "طريقة أخرى", "icon": "✨", "order": 6, "code_match": "other"},
    ]

    source_objs = {}
    for item in sources_data:
        obj, _ = PlatformDiscoverySource.objects.get_or_create(
            name=item["name"],
            defaults={"icon": item["icon"], "order": item["order"], "is_active": True},
        )
        source_objs[item["code_match"]] = obj

    # Backfill existing WorkerProfile how_heard to discovery_source
    for code, src in source_objs.items():
        WorkerProfile.objects.filter(how_heard=code, discovery_source__isnull=True).update(discovery_source=src)

    # Also backfill corresponding User.discovery_source where worker profile has it
    for profile in WorkerProfile.objects.filter(discovery_source__isnull=False).select_related("user"):
        if profile.user and not profile.user.discovery_source_id:
            profile.user.discovery_source = profile.discovery_source
            profile.user.save(update_fields=["discovery_source"])


def unseed_sources(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0047_platformdiscoverysource_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_sources, unseed_sources),
    ]

