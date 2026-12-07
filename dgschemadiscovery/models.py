from django.db import models


# Discovery starts with a schema that only allows an empty object.
# It isn't stored as a version, so every stored version has an anomaly.
EMPTY_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
}


class DatasetSchema(models.Model):
    """
    A JSON Schema that grows while SchemaDiscovery reads documents. Its versions hold the history.
    """

    name = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name


class DatasetSchemaVersion(models.Model):
    """
    A schema that accepts its anomaly, the document that the previous version rejected,
    as well as the anomalies of all earlier versions.
    """

    dataset_schema = models.ForeignKey(DatasetSchema, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    json_schema = models.JSONField()
    anomaly = models.JSONField(help_text="The document that caused this version")
    errors = models.JSONField(default=list, help_text="Validation errors of the anomaly against the previous version")
    explanation = models.TextField(blank=True, help_text="What the LLM says it changed")
    reconcile_rounds = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("dataset_schema", "number")
        constraints = [
            models.UniqueConstraint(fields=["dataset_schema", "number"], name="datasetschemaversion_unique_number"),
        ]

    def __str__(self) -> str:
        return f"{self.dataset_schema.name} v{self.number}"


class DatasetSchemaRejection(models.Model):
    """
    A document for which no new schema could be found that accepts it together with all earlier anomalies.
    """

    dataset_schema = models.ForeignKey(DatasetSchema, on_delete=models.CASCADE, related_name="rejections")
    based_on = models.ForeignKey(
        DatasetSchemaVersion, null=True, blank=True, on_delete=models.SET_NULL, related_name="rejections",
    )
    document = models.JSONField()
    candidate = models.JSONField(null=True, blank=True, help_text="The last candidate schema, if one got parsed")
    failures = models.JSONField(help_text="Problems with the last candidate and the documents it didn't accept")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("dataset_schema", "created_at")

    def __str__(self) -> str:
        return f"{self.dataset_schema.name} rejection {self.pk}"
