import io
import json
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from chaosdata.models import ChaosDataset


def write_archive(path: Path, members: dict[str, Any], mode: str = "w:xz") -> Path:
    """
    Writes a tar archive with a member for every item. Dicts and lists become JSON, bytes are written as-is
    and None makes a directory.
    """
    with tarfile.open(path, mode) as archive:
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            if content is None:
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
                continue
            data = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


class LoadChaosdataTests(TestCase):

    def setUp(self) -> None:
        # Archives get written to a temporary directory, and the command stores them in a temporary media directory
        self.directory = TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.media = self.root / "media"
        self.media_settings = override_settings(MEDIA_ROOT=self.media)
        self.media_settings.enable()

    def tearDown(self) -> None:
        self.media_settings.disable()
        self.directory.cleanup()

    def load(self, *args: Any, **kwargs: Any) -> str:
        output = io.StringIO()
        call_command("load_chaosdata", *args, stdout=output, **kwargs)
        return output.getvalue()

    def test_load_tar_xz(self) -> None:
        archive = write_archive(self.root / "set.tar.xz", {
            "set": None,
            "set/1.json": {"title": "one"},
            "set/2.json": {"title": "two", "tags": ["a"]},
            "set/._2.json": b"\x00\x01",
            "set/readme.txt": b"not a document",
            "3.json": {"title": "three"},
        })
        output = self.load("drift", str(archive), name="Drift")
        self.assertIn("Loaded 3 documents", output)
        self.assertIn("skipped 3", output)
        dataset = ChaosDataset.objects.get(slug="drift")
        self.assertEqual(dataset.name, "Drift")
        self.assertEqual(dataset.source_format, "tar")
        documents = list(dataset.documents.values_list("identifier", "data"))
        self.assertEqual(documents, [
            ("1", {"title": "one"}),
            ("2", {"title": "two", "tags": ["a"]}),
            ("3", {"title": "three"}),
        ])
        self.assertEqual(dataset.source_file.name, "chaosdata/set.tar.xz")
        self.assertEqual((self.media / "chaosdata" / "set.tar.xz").read_bytes(), archive.read_bytes())

    def test_load_tar_gz(self) -> None:
        archive = write_archive(self.root / "set.tar.gz", {"1.json": {"title": "one"}}, mode="w:gz")
        self.load("drift", str(archive))
        self.assertEqual(ChaosDataset.objects.get(slug="drift").documents.count(), 1)

    def test_load_in_batches(self) -> None:
        archive = write_archive(self.root / "set.tar.xz", {f"{index}.json": {"index": index} for index in range(1201)})
        self.load("drift", str(archive))
        dataset = ChaosDataset.objects.get(slug="drift")
        self.assertEqual(dataset.documents.count(), 1201)
        self.assertEqual(dataset.documents.last().data, {"index": 1200})

    def test_reject_bad_members(self) -> None:
        bad_archives = {
            "list": {"1.json": {"title": "one"}, "2.json": [1, 2]},
            "invalid": {"1.json": {"title": "one"}, "2.json": b"{not json"},
            "duplicate": {"a/1.json": {"title": "one"}, "b/1.json": {"title": "other"}},
        }
        for case, members in bad_archives.items():
            with self.subTest(case=case):
                archive = write_archive(self.root / f"{case}.tar.xz", members)
                with self.assertRaises(CommandError):
                    self.load(case, str(archive))
                self.assertFalse(ChaosDataset.objects.filter(slug=case).exists(), "Nothing should be saved")
        self.assertFalse((self.media / "chaosdata").exists(), "No file should be stored")

    def test_existing_dataset_needs_replace(self) -> None:
        archive = write_archive(self.root / "set.tar.xz", {"1.json": {"title": "one"}})
        self.load("drift", str(archive))
        with self.assertRaises(CommandError):
            self.load("drift", str(archive))

        other = write_archive(self.root / "other.tar.xz", {"7.json": {"title": "seven"}, "8.json": {"title": "eight"}})
        with self.captureOnCommitCallbacks(execute=True):
            self.load("drift", str(other), replace=True)
        dataset = ChaosDataset.objects.get(slug="drift")
        self.assertEqual(list(dataset.documents.values_list("identifier", flat=True)), ["7", "8"])
        self.assertEqual(dataset.source_file.name, "chaosdata/other.tar.xz")
        self.assertEqual(
            [path.name for path in (self.media / "chaosdata").iterdir()], ["other.tar.xz"],
            "The replaced file should be deleted",
        )

    def test_invalid_inputs(self) -> None:
        archive = write_archive(self.root / "set.tar.xz", {"1.json": {"title": "one"}})
        with self.assertRaises(CommandError):
            self.load("not a slug", str(archive))
        with self.assertRaises(CommandError):
            self.load("drift", str(self.root / "missing.tar.xz"))
        not_tar = self.root / "set.json"
        not_tar.write_text("{}")
        with self.assertRaises(CommandError):
            self.load("drift", str(not_tar))

    def test_other_formats_not_implemented(self) -> None:
        archive = write_archive(self.root / "set.tar.xz", {"1.json": {"title": "one"}})
        for source_format in ("ndjson", "dump"):
            with self.subTest(format=source_format):
                with self.assertRaises(NotImplementedError):
                    self.load("drift", str(archive), format=source_format)
