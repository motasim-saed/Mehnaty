# Generated manually: convert Job.profession_required CharField to FK.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0006_profession_activity_shopfields"),
        ("jobs", "0001_initial"),
    ]

    operations = [
        migrations.RemoveField(model_name="job", name="profession_required"),
        migrations.AddField(
            model_name="job",
            name="profession_required",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=models.SET_NULL,
                related_name="jobs", to="accounts.profession",
                verbose_name="المهنة المطلوبة",
            ),
        ),
    ]
