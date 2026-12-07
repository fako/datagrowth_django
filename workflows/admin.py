from django.contrib import admin

from web.admin import ResourceStorageAdmin

from .models import AdminUserStatsModel, WorkflowsResourceStorage


@admin.register(AdminUserStatsModel)
class AdminUserStatsAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "total_users",
        "users_with_email",
        "users_without_email",
        "created_at",
    )
    readonly_fields = ("created_at",)


admin.site.register(WorkflowsResourceStorage, ResourceStorageAdmin)
