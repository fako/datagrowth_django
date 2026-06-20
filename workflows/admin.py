from django.contrib import admin

from .models import AdminUserStatsModel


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
