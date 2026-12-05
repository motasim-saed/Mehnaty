from django.conf import settings
from django.db import migrations


def apply_sms_gateway_rls_policies(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    token = (getattr(settings, "GATEWAY_SECRET_TOKEN", "") or "Mehna!$%notfication_771").strip()
    escaped_token = token.replace("'", "''").replace("%", "%%")

    schema_editor.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                IF to_regclass('public.sms_requests') IS NOT NULL THEN
                    ALTER TABLE public.sms_requests ENABLE ROW LEVEL SECURITY;
                    GRANT SELECT, UPDATE ON public.sms_requests TO anon, authenticated;

                    DROP POLICY IF EXISTS sms_gateway_select_policy ON public.sms_requests;
                    CREATE POLICY sms_gateway_select_policy
                        ON public.sms_requests
                        FOR SELECT
                        TO anon, authenticated
                        USING (
                            secret_token = '{escaped_token}'
                            AND created_at > (NOW() - INTERVAL '24 hours')
                        );

                    DROP POLICY IF EXISTS sms_gateway_update_policy ON public.sms_requests;
                    CREATE POLICY sms_gateway_update_policy
                        ON public.sms_requests
                        FOR UPDATE
                        TO anon, authenticated
                        USING (
                            secret_token = '{escaped_token}'
                            AND status IN ('pending', 'sending')
                        )
                        WITH CHECK (
                            secret_token = '{escaped_token}'
                            AND status IN ('pending', 'sending', 'sent', 'failed')
                            AND is_verified = false
                        );
                END IF;

                IF to_regclass('public.gateway_servers') IS NOT NULL THEN
                    ALTER TABLE public.gateway_servers ENABLE ROW LEVEL SECURITY;
                    GRANT SELECT, UPDATE ON public.gateway_servers TO anon, authenticated;

                    DROP POLICY IF EXISTS gateway_servers_select_policy ON public.gateway_servers;
                    CREATE POLICY gateway_servers_select_policy
                        ON public.gateway_servers
                        FOR SELECT
                        TO anon, authenticated
                        USING (id = 'primary_sim');

                    DROP POLICY IF EXISTS gateway_servers_update_policy ON public.gateway_servers;
                    CREATE POLICY gateway_servers_update_policy
                        ON public.gateway_servers
                        FOR UPDATE
                        TO anon, authenticated
                        USING (id = 'primary_sim')
                        WITH CHECK (id = 'primary_sim');
                END IF;
            END IF;
        END $$;
        """
    )


def revert_sms_gateway_rls_policies(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('public.sms_requests') IS NOT NULL THEN
                DROP POLICY IF EXISTS sms_gateway_select_policy ON public.sms_requests;
                DROP POLICY IF EXISTS sms_gateway_update_policy ON public.sms_requests;
            END IF;
            IF to_regclass('public.gateway_servers') IS NOT NULL THEN
                DROP POLICY IF EXISTS gateway_servers_select_policy ON public.gateway_servers;
                DROP POLICY IF EXISTS gateway_servers_update_policy ON public.gateway_servers;
            END IF;
        END $$;
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0068_user_age_user_gender_user_notes_and_more"),
    ]

    operations = [
        migrations.RunPython(apply_sms_gateway_rls_policies, revert_sms_gateway_rls_policies),
    ]
