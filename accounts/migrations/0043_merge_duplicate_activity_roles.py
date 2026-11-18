from django.db import migrations


def _normalized_name(name):
    return (name or "").strip().lower()


def merge_duplicate_roles(apps, schema_editor):
    ActivityRole = apps.get_model("accounts", "ActivityRole")
    ShopProfile = apps.get_model("accounts", "ShopProfile")
    InstitutionProfile = apps.get_model("accounts", "InstitutionProfile")
    Job = apps.get_model("jobs", "Job")
    DirectJobSeekRequest = apps.get_model("jobs", "DirectJobSeekRequest")

    groups = {}
    for role in ActivityRole.objects.all().order_by("pk"):
        key = _normalized_name(role.name)
        if not key:
            continue
        groups.setdefault(key, []).append(role)

    for roles in groups.values():
        if len(roles) < 2:
            continue
        keeper, duplicates = roles[0], roles[1:]
        duplicate_ids = [role.pk for role in duplicates]

        new_activity_id = keeper.activity_id or next(
            (dup.activity_id for dup in duplicates if dup.activity_id), None
        )
        new_type_id = keeper.institution_type_id or next(
            (dup.institution_type_id for dup in duplicates if dup.institution_type_id),
            None,
        )

        keeper.is_academic = keeper.is_academic or any(r.is_academic for r in duplicates)
        keeper.is_teaching = keeper.is_teaching or any(r.is_teaching for r in duplicates)
        keeper.is_active = keeper.is_active or any(r.is_active for r in duplicates)
        for field in ("icon", "description", "profession_id", "specialization_id", "skill_id"):
            if not getattr(keeper, field):
                for dup in duplicates:
                    value = getattr(dup, field)
                    if value:
                        setattr(keeper, field, value)
                        break

        activity_ids = set(keeper.activities.values_list("pk", flat=True))
        type_ids = set(keeper.institution_types.values_list("pk", flat=True))
        shop_ids = set(keeper.shops.values_list("pk", flat=True))
        inst_ids = set(keeper.institutions.values_list("pk", flat=True))

        for dup in duplicates:
            if dup.activity_id:
                activity_ids.add(dup.activity_id)
                shop_ids.update(
                    ShopProfile.objects.filter(activity_id=dup.activity_id).values_list(
                        "pk", flat=True
                    )
                )
            if dup.institution_type_id:
                type_ids.add(dup.institution_type_id)
                inst_ids.update(
                    InstitutionProfile.objects.filter(
                        institution_type_id=dup.institution_type_id
                    ).values_list("pk", flat=True)
                )
            activity_ids.update(dup.activities.values_list("pk", flat=True))
            type_ids.update(dup.institution_types.values_list("pk", flat=True))
            shop_ids.update(dup.shops.values_list("pk", flat=True))
            inst_ids.update(dup.institutions.values_list("pk", flat=True))

        if new_activity_id:
            activity_ids.add(new_activity_id)
            shop_ids.update(
                ShopProfile.objects.filter(activity_id=new_activity_id).values_list(
                    "pk", flat=True
                )
            )
        if new_type_id:
            type_ids.add(new_type_id)
            inst_ids.update(
                InstitutionProfile.objects.filter(
                    institution_type_id=new_type_id
                ).values_list("pk", flat=True)
            )

        Job.objects.filter(activity_role_id__in=duplicate_ids).update(
            activity_role_id=keeper.pk
        )
        DirectJobSeekRequest.objects.filter(activity_role_id__in=duplicate_ids).update(
            activity_role_id=keeper.pk
        )
        ActivityRole.objects.filter(pk__in=duplicate_ids).delete()

        keeper.activity_id = new_activity_id
        keeper.institution_type_id = new_type_id
        keeper.save()

        if activity_ids:
            keeper.activities.add(*activity_ids)
        if type_ids:
            keeper.institution_types.add(*type_ids)
        if shop_ids:
            keeper.shops.add(*shop_ids)
        if inst_ids:
            keeper.institutions.add(*inst_ids)

        Job.objects.filter(activity_role_id__in=duplicate_ids).update(
            activity_role_id=keeper.pk
        )
        DirectJobSeekRequest.objects.filter(activity_role_id__in=duplicate_ids).update(
            activity_role_id=keeper.pk
        )
        ActivityRole.objects.filter(pk__in=duplicate_ids).delete()


def backfill_links(apps, schema_editor):
    ActivityRole = apps.get_model("accounts", "ActivityRole")
    ShopProfile = apps.get_model("accounts", "ShopProfile")
    InstitutionProfile = apps.get_model("accounts", "InstitutionProfile")

    for role in ActivityRole.objects.all().iterator():
        shop_ids = set(role.shops.values_list("pk", flat=True))
        inst_ids = set(role.institutions.values_list("pk", flat=True))
        activity_ids = set(role.activities.values_list("pk", flat=True))
        type_ids = set(role.institution_types.values_list("pk", flat=True))
        if role.activity_id:
            activity_ids.add(role.activity_id)
        if role.institution_type_id:
            type_ids.add(role.institution_type_id)
        if activity_ids:
            shop_ids.update(
                ShopProfile.objects.filter(activity_id__in=activity_ids).values_list(
                    "pk", flat=True
                )
            )
        if type_ids:
            inst_ids.update(
                InstitutionProfile.objects.filter(
                    institution_type_id__in=type_ids
                ).values_list("pk", flat=True)
            )
        if shop_ids:
            role.shops.add(*shop_ids)
        if inst_ids:
            role.institutions.add(*inst_ids)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0042_activityrole_shop_institution_links"),
        ("jobs", "0010_job_max_applicants_alter_job_status"),
    ]

    operations = [
        migrations.RunPython(merge_duplicate_roles, migrations.RunPython.noop),
        migrations.RunPython(backfill_links, migrations.RunPython.noop),
    ]
