from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0025_academicworkersubscription_craftworkersubscription_and_more"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            DO $$
            DECLARE r record;
            BEGIN
              FOR r IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
                EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', r.tablename);
              END LOOP;
            END $$;
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
