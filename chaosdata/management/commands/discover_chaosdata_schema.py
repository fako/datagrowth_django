import json
from dataclasses import asdict
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from datagrowth.processors import TransformProcessor

from chaosdata.models import ChaosDataset
from chaosdata.resources import ChaosdataResource
from dgschemadiscovery.models import DatasetSchema
from dgschemadiscovery.processors import SchemaDiscovery
from dgschemadiscovery.resources import SchemaDiscoveryPromptResource


class Command(BaseCommand):
    help = "Discovers the JSON Schema of a chaosdata dataset with an LLM, reading the documents page by page."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("slug", help="Slug of the dataset to discover the schema of")
        parser.add_argument("--schema", default=None, help="Name of the schema to grow (default: chaosdata:<slug>)")
        parser.add_argument("--limit", type=int, default=None, help="Stop after this many documents")
        parser.add_argument(
            "--page-size", type=int, default=settings.CHAOSDATA_PAGE_SIZE,
            help=f"Documents per page (default: {settings.CHAOSDATA_PAGE_SIZE})",
        )
        parser.add_argument(
            "--reset", action="store_true",
            help="Delete earlier versions and rejections of the schema to start from an empty schema",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        slug: str = options["slug"]
        name: str = options["schema"] or f"chaosdata:{slug}"
        if not ChaosDataset.objects.filter(slug=slug).exists():
            raise CommandError(f"Dataset '{slug}' does not exist. Load it with load_chaosdata first.")
        # Datagrowth only refuses a missing key, while an empty key would get sent and refused by the LLM vendor
        if not SchemaDiscoveryPromptResource().config.api_key:
            raise CommandError("Discovery asks an LLM and needs an API key. Set DATAGROWTH_ANTHROPIC_API_KEY.")
        if options["reset"]:
            DatasetSchema.objects.filter(name=name).delete()

        # Read the documents through the endpoints and discover the schema of what the objective returns
        resource = ChaosdataResource().extract(dataset=slug, page=1, page_size=options["page_size"])
        transformer = TransformProcessor({
            "objective": {"@": "$.results", "id": "$.id", "data": "$.data"},
        })
        discovery = SchemaDiscovery({"schema": name, "max_documents": options["limit"]})
        report = discovery.discover(resource, transformer)

        # Report what happened, the rejections and the schema that came out
        dataset_schema = DatasetSchema.objects.get(name=name)
        self.stdout.write("Report:")
        self.stdout.write(json.dumps(asdict(report), indent=2))
        rejections = list(dataset_schema.rejections.select_related("based_on"))
        self.stdout.write(f"Rejections ({len(rejections)}):")
        for rejection in rejections:
            based_on = f"v{rejection.based_on.number}" if rejection.based_on else "the empty schema"
            document_id = rejection.document.get("id") if isinstance(rejection.document, dict) else None
            self.stdout.write(f"- document {document_id}, based on {based_on}:")
            self.stdout.write(json.dumps(rejection.failures, indent=2, ensure_ascii=False))
        latest = dataset_schema.versions.order_by("-number").first()
        if latest is None:
            self.stdout.write("No schema versions yet.")
            return
        self.stdout.write(f"Latest schema (v{latest.number}):")
        self.stdout.write(json.dumps(latest.json_schema, indent=2, ensure_ascii=False))
