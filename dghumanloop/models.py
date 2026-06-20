import json
import uuid
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.db import models


class HumanLoopRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        INPUT_REQUIRED = "input_required", "Input required"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        CONSUMED = "consumed", "Consumed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workflow_slug = models.SlugField(max_length=100)
    owner = models.ForeignKey(
        get_user_model(),
        on_delete=models.CASCADE,
        related_name="human_loop_runs",
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.RUNNING,
    )
    encrypted_payload = models.BinaryField(blank=True, default=bytes)
    current_schema = models.JSONField(default=dict, blank=True)
    errors = models.JSONField(default=dict, blank=True)
    failure_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("owner", "status")),
            models.Index(fields=("workflow_slug", "status")),
        ]

    @staticmethod
    def _fernet() -> Fernet:
        key = settings.HUMANLOOP_ENCRYPTION_KEY
        if not key:
            raise ImproperlyConfigured("HUMANLOOP_ENCRYPTION_KEY must be configured.")
        try:
            return Fernet(key.encode("ascii") if isinstance(key, str) else key)
        except (TypeError, ValueError) as error:
            raise ImproperlyConfigured("HUMANLOOP_ENCRYPTION_KEY is not a valid Fernet key.") from error

    def set_payload(self, payload: dict[str, Any]) -> None:
        serialized = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        self.encrypted_payload = self._fernet().encrypt(serialized)

    def get_payload(self) -> dict[str, Any]:
        if not self.encrypted_payload:
            return {}
        try:
            serialized = self._fernet().decrypt(bytes(self.encrypted_payload))
        except InvalidToken as error:
            raise ValueError("Human-loop payload could not be decrypted.") from error
        value = json.loads(serialized)
        if not isinstance(value, dict):
            raise ValueError("Human-loop payload must be a JSON object.")
        return value

    def clear_payload(self) -> None:
        self.encrypted_payload = b""
        self.current_schema = {}
        self.errors = {}
