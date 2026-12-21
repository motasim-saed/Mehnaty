from django.db import migrations


def revoke_gateway_servers_and_cleanup_0069(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute(
        """
        DO $$
        DECLARE
            pol RECORD;
        BEGIN
            IF to_regclass('public.gateway_servers') IS NOT NULL THEN
                FOR pol IN
                    SELECT policyname
                    FROM pg_policies
                    WHERE schemaname = 'public' AND tablename = 'gateway_servers'
                LOOP
                    EXECUTE format('DROP POLICY IF EXISTS %%I ON public.gateway_servers', pol.policyname);
                END LOOP;
                REVOKE ALL ON TABLE public.gateway_servers FROM anon, authenticated;
            END IF;

            IF to_regclass('public.sms_requests') IS NOT NULL THEN
                FOR pol IN
                    SELECT policyname
                    FROM pg_policies
                    WHERE schemaname = 'public' AND tablename = 'sms_requests'
                LOOP
                    EXECUTE format('DROP POLICY IF EXISTS %%I ON public.sms_requests', pol.policyname);
                END LOOP;
                REVOKE ALL ON TABLE public.sms_requests FROM anon, authenticated;

                IF EXISTS (
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'sms_requests'
                      AND column_name = 'secret_token'
                ) THEN
                    ALTER TABLE public.sms_requests ALTER COLUMN secret_token DROP DEFAULT;
                END IF;
            END IF;
        END $$;
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0085_revoke_sms_requests_privileges"),
    ]

    operations = [
        migrations.RunPython(revoke_gateway_servers_and_cleanup_0069, migrations.RunPython.noop),
    ]

