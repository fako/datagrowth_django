from django.contrib import admin

from web.admin import PromptResourceStorageAdmin

from .models import ChaosDataset, ChaosDocument, ChaosdataResourceStorage


@admin.register(ChaosDataset)
class ChaosDatasetAdmin(admin.ModelAdmin):
    list_display = ("slug", "name", "source_format", "created_at", "updated_at")
    search_fields = ("slug", "name")
    readonly_fields = ("source_file", "created_at", "updated_at")


@admin.register(ChaosDocument)
class ChaosDocumentAdmin(admin.ModelAdmin):
    list_display = ("identifier", "dataset", "created_at")
    list_filter = ("dataset",)
    search_fields = ("identifier",)
    readonly_fields = ("dataset", "identifier", "data", "created_at")


admin.site.register(ChaosdataResourceStorage, PromptResourceStorageAdmin)
