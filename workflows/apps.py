from django.apps import AppConfig
from django.conf import settings


class WorkflowsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "workflows"

    def ready(self) -> None:
        from datagrowth.registry import DATAGROWTH_REGISTRY, Tag
        from datagrowth.resources.http.extractors.requests import RequestsExtractor  # noqa: F401

        from dghumanloop.registry import register_session_workflow

        from .resources import (
            AdminLoginPageResource,
            AdminLoginSubmitResource,
            AdminUserListResource,
            AdminUserStatsSessionResource,
        )

        base_url = settings.WORKFLOWS_ADMIN_BASE_URL
        AdminLoginPageResource.URI_TEMPLATE = f"{base_url}/admin/login/"
        AdminLoginSubmitResource.URI_TEMPLATE = f"{base_url}/admin/login/"
        AdminUserListResource.URI_TEMPLATE = f"{base_url}/admin/auth/user/?p={{page}}"

        resource_tag = Tag(category="resource", value="admin_user_stats_session")
        DATAGROWTH_REGISTRY.register_resource(resource_tag, AdminUserStatsSessionResource)
        register_session_workflow(
            slug="admin-user-stats",
            title="Count admin users by email TLD",
            resource_tag=resource_tag,
            completion_url_name="workflows:admin-user-stats-complete",
        )
