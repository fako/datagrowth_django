from django.db import models

from dghumanloop.models import HumanLoopRun


class AdminUserStatsModel(models.Model):
    run = models.OneToOneField(
        HumanLoopRun,
        on_delete=models.PROTECT,
        related_name="admin_user_stats",
    )
    total_users = models.PositiveIntegerField()
    users_with_email = models.PositiveIntegerField()
    users_without_email = models.PositiveIntegerField()
    tld_counts = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
