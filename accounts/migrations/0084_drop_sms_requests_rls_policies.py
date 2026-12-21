from django.db import migrations


def drop_sms_requests_rls_policies(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute(
        """
        DO $$
        DECLARE
            pol RECORD;
        BEGIN
            IF to_regclass('public.sms_requests') IS NOT NULL THEN
                FOR pol IN
                    SELECT policyname
                    FROM pg_policies
                    WHERE schemaname = 'public' AND tablename = 'sms_requests'
                LOOP
                    EXECUTE format('DROP POLICY IF EXISTS %%I ON public.sms_requests', pol.policyname);
                END LOOP;
            END IF;
        END $$;
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0083_user_is_blocked"),
    ]

    operations = [
        migrations.RunPython(drop_sms_requests_rls_policies, migrations.RunPython.noop),
    ]

