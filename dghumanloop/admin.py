from django.contrib import admin

from .models import HumanLoopRun


@admin.register(HumanLoopRun)
class HumanLoopRunAdmin(admin.ModelAdmin):
    list_display = ("id", "workflow_slug", "owner", "status", "created_at", "updated_at")
    list_filter = ("workflow_slug", "status")
    search_fields = ("id", "owner__username")
    readonly_fields = ("encrypted_payload", "created_at", "updated_at")
