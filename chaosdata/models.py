from django.db import models

from datagrowth.django.resources.models import ResourceStorageModel
from datagrowth.registry import Tag


class ChaosDataset(models.Model):
    """
    A set of loosely structured JSON documents, loaded with the load_chaosdata command.
    """

    class SourceFormat(models.TextChoices):
        TAR = "tar", "Tar archive of <id>.json files"
        NDJSON = "ndjson", "Newline delimited JSON"
        DUMP = "dump", "Single dump file"

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=255, blank=True)
    source_format = models.CharField(max_length=16, choices=SourceFormat.choices)
    source_file = models.FileField(upload_to="chaosdata/", blank=True, help_text="The file the dataset got loaded from")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("slug",)

    def __str__(self) -> str:
        return self.slug


class ChaosDocument(models.Model):
    """
    One document of a dataset. The identifier is the id that the dataset gave, like <id> in <id>.json.
    Ordering by primary key follows the load order, which keeps pagination stable.
    """

    dataset = models.ForeignKey(ChaosDataset, on_delete=models.CASCADE, related_name="documents")
    identifier = models.CharField(max_length=255)
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(fields=["dataset", "identifier"], name="chaosdocument_unique_identifier"),
        ]

    def __str__(self) -> str:
        return f"{self.dataset.slug}/{self.identifier}"


class ChaosdataResourceStorage(ResourceStorageModel):
    """
    Stores the LLM responses of schema discovery runs on chaosdata.
    Identical prompts load from this table, which makes reruns over the same data cheap and reproducible.
    Only list prompt Resources here: the admin shows these rows as prompts with answers.
    Other Resources need a storage model of their own.
    """

    DGRESOURCES: list[Tag] | None = [
        Tag(category="resource", value="schemadiscoverypromptresource"),
    ]
