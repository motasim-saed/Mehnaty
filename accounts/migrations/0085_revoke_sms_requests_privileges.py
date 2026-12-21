from django.db import migrations


def revoke_sms_requests_privileges(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.sms_requests') IS NOT NULL THEN
                REVOKE ALL ON TABLE public.sms_requests FROM anon, authenticated;
            END IF;
        END $$;
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0084_drop_sms_requests_rls_policies"),
    ]

    operations = [
        migrations.RunPython(revoke_sms_requests_privileges, migrations.RunPython.noop),
    ]

