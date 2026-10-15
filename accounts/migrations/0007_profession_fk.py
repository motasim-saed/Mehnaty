# Generated manually: convert WorkerProfile profession CharFields to FKs.
# Safe: old columns held text codes; new FK columns start empty (tables have no rows).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0006_profession_activity_shopfields"),
    ]

    operations = [
        migrations.RemoveField(model_name="workerprofile", name="profession"),
        migrations.RemoveField(model_name="workerprofile", name="profession_2"),
        migrations.RemoveField(model_name="workerprofile", name="profession_3"),
        migrations.AddField(
            model_name="workerprofile",
            name="profession",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=models.SET_NULL,
                related_name="primary_workers", to="accounts.profession",
                verbose_name=" الرئيسية ★",
            ),
        ),
        migrations.AddField(
            model_name="workerprofile",
            name="profession_2",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=models.SET_NULL,
                related_name="secondary_workers", to="accounts.profession",
                verbose_name=" إضافية (2)",
            ),
        ),
        migrations.AddField(
            model_name="workerprofile",
            name="profession_3",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=models.SET_NULL,
                related_name="third_workers", to="accounts.profession",
                verbose_name=" إضافية (3)",
            ),
        ),
    ]
