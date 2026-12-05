from django.db import models

from datagrowth.django.resources.models import ResourceStorageModel
from datagrowth.registry import Tag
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


class WorkflowsResourceStorage(ResourceStorageModel):
    """
    Stores Resources that use Datagrowth's DjangoStorage. A Resource opts in by setting
    STORAGE = Tag(category="storage", value="django") and by getting listed below with its lowercased class name,
    for example Tag(category="resource", value="myhttpresource").
    The admin user stats Resources are deliberately left out: their login steps must always run live,
    and the user list carries the admin session cookie in its signature.
    """

    DGRESOURCES: list[Tag] | None = []
