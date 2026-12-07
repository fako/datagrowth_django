import json
from typing import Any

from django.contrib import admin
from django.utils.html import format_html

from .models import DatasetSchema, DatasetSchemaRejection, DatasetSchemaVersion


def pretty_json(value: Any) -> str:
    return format_html("<pre>{}</pre>", json.dumps(value, indent=2, ensure_ascii=False))


class ReadOnlyAdmin(admin.ModelAdmin):

    def has_add_permission(self, request: Any) -> bool:
        return False

    def has_change_permission(self, request: Any, obj: Any = None) -> bool:
        return False


@admin.register(DatasetSchema)
class DatasetSchemaAdmin(ReadOnlyAdmin):
    list_display = ("name", "created_at", "updated_at")
    search_fields = ("name",)


@admin.register(DatasetSchemaVersion)
class DatasetSchemaVersionAdmin(ReadOnlyAdmin):
    list_display = ("dataset_schema", "number", "reconcile_rounds", "created_at")
    list_filter = ("dataset_schema",)
    fields = (
        "dataset_schema", "number", "reconcile_rounds", "explanation", "created_at",
        "pretty_json_schema", "pretty_errors", "pretty_anomaly",
    )
    readonly_fields = fields

    @admin.display(description="JSON schema")
    def pretty_json_schema(self, obj: DatasetSchemaVersion) -> str:
        return pretty_json(obj.json_schema)

    @admin.display(description="errors")
    def pretty_errors(self, obj: DatasetSchemaVersion) -> str:
        return pretty_json(obj.errors)

    @admin.display(description="anomaly")
    def pretty_anomaly(self, obj: DatasetSchemaVersion) -> str:
        return pretty_json(obj.anomaly)


@admin.register(DatasetSchemaRejection)
class DatasetSchemaRejectionAdmin(ReadOnlyAdmin):
    list_display = ("dataset_schema", "based_on", "created_at")
    list_filter = ("dataset_schema",)
    fields = ("dataset_schema", "based_on", "created_at", "pretty_failures", "pretty_candidate", "pretty_document")
    readonly_fields = fields

    @admin.display(description="failures")
    def pretty_failures(self, obj: DatasetSchemaRejection) -> str:
        return pretty_json(obj.failures)

    @admin.display(description="candidate")
    def pretty_candidate(self, obj: DatasetSchemaRejection) -> str:
        return pretty_json(obj.candidate)

    @admin.display(description="document")
    def pretty_document(self, obj: DatasetSchemaRejection) -> str:
        return pretty_json(obj.document)
