import json
import re
import tarfile
from pathlib import Path
from typing import Any

from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.core.validators import validate_slug
from django.db import transaction

from chaosdata.models import ChaosDataset, ChaosDocument


DOCUMENT_NAME = re.compile(r"^(?P<identifier>[^/]{1,255})\.json$")
BATCH_SIZE = 500


class Command(BaseCommand):
    help = (
        "Loads a dataset of JSON documents into chaosdata. "
        "The tar format reads an archive (.tar.xz, .tar.gz, ...) where every <id>.json file holds one JSON object."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("slug", help="Slug of the dataset, used in /chaosdata/<slug>/")
        parser.add_argument("path", type=Path, help="Path to the file to load")
        parser.add_argument(
            "--format", default=ChaosDataset.SourceFormat.TAR.value,
            choices=[choice.value for choice in ChaosDataset.SourceFormat],
            help="Format of the file to load (default: tar)",
        )
        parser.add_argument("--name", default="", help="Human readable name of the dataset")
        parser.add_argument(
            "--replace", action="store_true",
            help="Replace the documents of an existing dataset instead of refusing to load",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        slug: str = options["slug"]
        path: Path = options["path"]
        source_format: str = options["format"]
        name: str = options["name"]
        replace: bool = options["replace"]

        # Validate the inputs before touching the database
        if source_format == ChaosDataset.SourceFormat.NDJSON:
            raise NotImplementedError("Loading chaosdata from NDJSON is not implemented yet.")
        if source_format == ChaosDataset.SourceFormat.DUMP:
            raise NotImplementedError("Loading chaosdata from a single dump file is not implemented yet.")
        try:
            validate_slug(slug)
        except ValidationError:
            raise CommandError(f"'{slug}' is not a valid slug.")
        if not path.is_file():
            raise CommandError(f"File '{path}' does not exist.")

        # Read the archive member by member and save documents in batches.
        # Everything happens in one transaction, so a bad member means that nothing gets saved.
        # The file itself gets stored in media/chaosdata/ once all documents loaded.
        loaded = 0
        skipped = 0
        identifiers: set[str] = set()
        try:
            with transaction.atomic():
                dataset = ChaosDataset.objects.filter(slug=slug).first()
                if dataset is not None and not replace:
                    raise CommandError(f"Dataset '{slug}' exists already. Use --replace to load it again.")
                previous_file = dataset.source_file.name if dataset is not None else ""
                if dataset is None:
                    dataset = ChaosDataset.objects.create(slug=slug, name=name, source_format=source_format)
                else:
                    dataset.documents.all().delete()
                    dataset.name = name or dataset.name
                    dataset.source_format = source_format
                    dataset.save()

                batch: list[ChaosDocument] = []
                with tarfile.open(path, "r:*") as archive:
                    for member in archive:
                        # Only regular <id>.json files are documents. Directories, links, hidden files
                        # (like macOS ._ files) and other names get skipped.
                        basename = member.name.rsplit("/", 1)[-1]
                        match = DOCUMENT_NAME.match(basename)
                        if not member.isfile() or match is None or basename.startswith("."):
                            skipped += 1
                            continue
                        identifier = match["identifier"]
                        if identifier in identifiers:
                            raise CommandError(f"Duplicate document id '{identifier}' at member '{member.name}'.")
                        identifiers.add(identifier)

                        member_file = archive.extractfile(member)
                        if member_file is None:
                            raise CommandError(f"Could not read member '{member.name}'.")
                        try:
                            data = json.loads(member_file.read())
                        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                            raise CommandError(f"Member '{member.name}' is not valid JSON: {exc}") from exc
                        if not isinstance(data, dict):
                            raise CommandError(
                                f"Member '{member.name}' should contain one JSON object, "
                                f"but contains a {type(data).__name__}."
                            )

                        batch.append(ChaosDocument(dataset=dataset, identifier=identifier, data=data))
                        if len(batch) >= BATCH_SIZE:
                            ChaosDocument.objects.bulk_create(batch)
                            loaded += len(batch)
                            batch = []
                    ChaosDocument.objects.bulk_create(batch)
                    loaded += len(batch)

                # Keep the file the dataset came from. A replaced file goes once the new one is committed.
                with path.open("rb") as source_file:
                    dataset.source_file.save(path.name, File(source_file), save=False)
                dataset.save()
                if previous_file:
                    transaction.on_commit(lambda: default_storage.delete(previous_file))
        except tarfile.TarError as exc:
            raise CommandError(f"Could not read '{path}' as a tar archive: {exc}") from exc

        self.stdout.write(
            f"Loaded {loaded} documents into dataset '{slug}', skipped {skipped} archive members. "
            f"Stored the file as {dataset.source_file.name}."
        )
