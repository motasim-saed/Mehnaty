from django.db import migrations


def enable_rls(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("""
            DO $$
            DECLARE r record;
            BEGIN
              FOR r IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
                EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', r.tablename);
              END LOOP;
            END $$;
        """)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0025_academicworkersubscription_craftworkersubscription_and_more"),
    ]

    operations = [
        migrations.RunPython(enable_rls, reverse_code=migrations.RunPython.noop),
    ]
