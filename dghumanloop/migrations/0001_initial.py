import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="HumanLoopRun",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("workflow_slug", models.SlugField(max_length=100)),
                ("status", models.CharField(choices=[("running", "Running"), ("input_required", "Input required"), ("completed", "Completed"), ("failed", "Failed"), ("consumed", "Consumed")], default="running", max_length=24)),
                ("encrypted_payload", models.BinaryField(blank=True, default=bytes)),
                ("current_schema", models.JSONField(blank=True, default=dict)),
                ("errors", models.JSONField(blank=True, default=dict)),
                ("failure_message", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="human_loop_runs", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-created_at",)},
        ),
        migrations.AddIndex(
            model_name="humanlooprun",
            index=models.Index(fields=["owner", "status"], name="dghumanloop_owner_i_b26ace_idx"),
        ),
        migrations.AddIndex(
            model_name="humanlooprun",
            index=models.Index(fields=["workflow_slug", "status"], name="dghumanloop_workflo_290b63_idx"),
        ),
    ]
