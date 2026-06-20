import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("dghumanloop", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AdminUserStatsModel",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("total_users", models.PositiveIntegerField()),
                ("users_with_email", models.PositiveIntegerField()),
                ("users_without_email", models.PositiveIntegerField()),
                ("tld_counts", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("run", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="admin_user_stats", to="dghumanloop.humanlooprun")),
            ],
            options={"ordering": ("-created_at",)},
        ),
    ]
