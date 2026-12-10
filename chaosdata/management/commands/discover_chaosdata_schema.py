import json
from dataclasses import asdict
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from tqdm import tqdm

from datagrowth.processors import TransformProcessor

from chaosdata.models import ChaosDataset
from chaosdata.resources import ChaosdataResource
from dgschemadiscovery.models import DatasetSchema
from dgschemadiscovery.processors import DiscoveryReport, SchemaDiscovery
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
        dataset = ChaosDataset.objects.filter(slug=slug).first()
        if dataset is None:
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

        # Show a progress bar over the documents that discovery will see, with the outcomes so far as postfix.
        # The bar writes to sys.stderr, because Django's OutputWrapper adds a newline to every write.
        total = dataset.documents.count()
        if options["limit"] is not None:
            total = min(total, options["limit"])
        with tqdm(total=total, unit="doc", desc=name) as progress_bar:
            def show_progress(progress_report: DiscoveryReport) -> None:
                progress_bar.update(progress_report.documents_seen - progress_bar.n)
                progress_bar.set_postfix(
                    versions=progress_report.versions_created,
                    rejections=progress_report.rejections,
                    prompts=progress_report.prompts_sent,
                )
            report = discovery.discover(resource, transformer, progress=show_progress)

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
