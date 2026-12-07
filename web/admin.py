import base64
import json
from typing import Any

from django.contrib import admin
from django.core.files.storage import default_storage
from django.db.models import QuerySet
from django.db.models.fields.json import KeyTextTransform
from django.http import HttpRequest
from django.utils.html import format_html, format_html_join

from datagrowth.django.resources.storage import DjangoStorage
from datagrowth.registry import DATAGROWTH_REGISTRY


class ResourceStorageAdmin(admin.ModelAdmin):
    """
    Shows the Resources that DjangoStorage stored in a ResourceStorageModel. Register it for each storage model:

        admin.site.register(MyResourceStorage, ResourceStorageAdmin)

    Rows are read-only, because Datagrowth writes them. Deleting rows is allowed and also deletes their files,
    which is how stored Resources get purged by hand.
    Use PromptResourceStorageAdmin for storage models that only hold prompt Resources.
    """

    list_display = ("short_uri", "type", "status", "success", "created_at", "purge_at")
    list_filter = ("type", "status", "created_at", "purge_at")
    search_fields = ("hash", "signature__uri")
    date_hierarchy = "created_at"
    ordering = ("-created_at",)
    list_per_page = 50
    fields = (
        "id", "type", "uri", "hash", "status", "created_at", "modified_at", "purge_at", "files",
        "pretty_signature", "pretty_result", "pretty_metadata", "pretty_config",
    )
    readonly_fields = fields

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def get_queryset(self, request: HttpRequest) -> QuerySet:
        # Signatures and results can be large, like prompts with whole documents, so the list doesn't load them
        queryset = super().get_queryset(request).annotate(signature_uri=KeyTextTransform("uri", "signature"))
        if request.resolver_match is not None and request.resolver_match.url_name.endswith("_changelist"):
            queryset = queryset.defer("signature", "result", "config", "metadata")
        return queryset

    #####################
    # List
    #####################

    @admin.display(description="uri", ordering="signature_uri")
    def short_uri(self, obj: Any) -> str:
        uri = obj.signature_uri or ""
        return uri if len(uri) <= 100 else uri[:100] + "..."

    @admin.display(description="success", boolean=True)
    def success(self, obj: Any) -> bool:
        return 200 <= obj.status < 300

    #####################
    # Detail
    #####################

    @admin.display(description="uri")
    def uri(self, obj: Any) -> str:
        return obj.signature.get("uri", "")

    @admin.display(description="files")
    def files(self, obj: Any) -> str:
        storage = DATAGROWTH_REGISTRY.get_storage(DjangoStorage.tag)
        directory = storage.get_directory_name(obj._meta.app_label, obj.type.value, obj.hash)
        try:
            _, filenames = default_storage.listdir(directory)
        except FileNotFoundError:
            return "-"
        if not filenames:
            return "-"
        return format_html_join("\n", "<div>{}/{}</div>", ((directory, filename) for filename in sorted(filenames)))

    @admin.display(description="signature")
    def pretty_signature(self, obj: Any) -> str:
        return format_html("<pre>{}</pre>", json.dumps(obj.signature, indent=2, ensure_ascii=False))

    @admin.display(description="result")
    def pretty_result(self, obj: Any) -> str:
        # The body is shown parsed when it is JSON, so that it doesn't show as one escaped string
        if not isinstance(obj.result, dict):
            return "-"
        result = dict(obj.result)
        body = self._parse_body(obj.result)
        if body is not None:
            result["body"] = body
        return format_html("<pre>{}</pre>", json.dumps(result, indent=2, ensure_ascii=False))

    @admin.display(description="metadata")
    def pretty_metadata(self, obj: Any) -> str:
        return format_html("<pre>{}</pre>", json.dumps(obj.metadata, indent=2, ensure_ascii=False))

    @admin.display(description="config")
    def pretty_config(self, obj: Any) -> str:
        return format_html("<pre>{}</pre>", json.dumps(obj.config, indent=2, ensure_ascii=False))

    @staticmethod
    def _parse_body(result: Any) -> Any:
        """
        Returns the body of a stored Result: parsed when it is JSON, a description when it is binary,
        and None when there is no body or when it isn't JSON.
        """
        if not isinstance(result, dict) or result.get("body") is None:
            return None
        if result.get("body_encoding") == "base64":
            return f"<binary, {len(base64.b64decode(result['body']))} bytes>"
        try:
            return json.loads(result["body"])
        except json.JSONDecodeError:
            return None


class PromptResourceStorageAdmin(ResourceStorageAdmin):
    """
    Shows the prompt Resources that DjangoStorage stored in a ResourceStorageModel.
    Next to everything that ResourceStorageAdmin shows, the prompt and the answer of the LLM get shown as text.
    Only register it for storage models that hold nothing but prompt Resources.
    """

    fields = (
        "id", "type", "uri", "hash", "status", "created_at", "modified_at", "purge_at", "files",
        "prompt", "answer", "pretty_signature", "pretty_result", "pretty_metadata", "pretty_config",
    )
    readonly_fields = fields

    @admin.display(description="prompt")
    def prompt(self, obj: Any) -> str:
        # Prompt Resources send a list of messages, both for Anthropic and OpenAI
        data = obj.signature.get("data")
        messages = data.get("messages") if isinstance(data, dict) else None
        if not isinstance(messages, list):
            return "-"
        return format_html_join(
            "\n", "<p><strong>{}</strong></p><pre style=\"white-space: pre-wrap\">{}</pre>",
            ((message.get("role", ""), message.get("content", "")) for message in messages if isinstance(message, dict))
        )

    @admin.display(description="answer")
    def answer(self, obj: Any) -> str:
        # The text of an LLM answer: content blocks for Anthropic and choices for OpenAI.
        # An answer that is JSON, like structured output, gets pretty printed.
        body = self._parse_body(obj.result)
        if not isinstance(body, dict):
            return "-"
        texts = [
            block["text"] for block in body.get("content", [])
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        ]
        texts += [
            choice["message"]["content"] for choice in body.get("choices", [])
            if isinstance(choice, dict) and isinstance(choice.get("message"), dict)
            and isinstance(choice["message"].get("content"), str)
        ]
        if not texts:
            return "-"
        text = "".join(texts)
        try:
            text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except json.JSONDecodeError:
            pass
        return format_html("<pre style=\"white-space: pre-wrap\">{}</pre>", text)
