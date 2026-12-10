import json
from typing import Any

from django.test import SimpleTestCase, TestCase

from datagrowth.processors import TransformProcessor

from dgschemadiscovery.models import EMPTY_SCHEMA, DatasetSchema, DatasetSchemaRejection
from dgschemadiscovery.processors import CUT_MARKER, DiscoveryReport, SchemaDiscovery
from dgschemadiscovery.tests.fakes import FakeDocumentsResource, FakeSchemaPromptResource


DRAFT = "https://json-schema.org/draft/2020-12/schema"

# Documents in these tests look like {"data": {"name": ...}}, which is what the transformer below makes of them
NAME_STRING = {
    "$schema": DRAFT, "type": "object", "additionalProperties": False,
    "properties": {
        "data": {"type": "object", "additionalProperties": False, "properties": {"name": {"type": "string"}}},
    },
}
NAME_INTEGER = {
    "$schema": DRAFT, "type": "object", "additionalProperties": False,
    "properties": {
        "data": {"type": "object", "additionalProperties": False, "properties": {"name": {"type": "integer"}}},
    },
}
NAME_ANY = {
    "$schema": DRAFT, "type": "object", "additionalProperties": False,
    "properties": {
        "data": {
            "type": "object", "additionalProperties": False,
            "properties": {"name": {"type": ["integer", "string"]}},
        },
    },
}
NAME_ANY_REQUIRED = {
    "$schema": DRAFT, "type": "object", "additionalProperties": False,
    "properties": {
        "data": {
            "type": "object", "additionalProperties": False, "required": ["name"],
            "properties": {"name": {"type": ["integer", "string"]}},
        },
    },
}
NAME_OPEN = {
    "$schema": DRAFT, "type": "object", "additionalProperties": False,
    "properties": {
        "data": {"type": "object", "properties": {"name": {"type": "string"}}},
    },
}


class SchemaChecksTests(SimpleTestCase):

    def setUp(self) -> None:
        self.discovery = SchemaDiscovery({"schema": "test"})

    def test_validate(self) -> None:
        issues = self.discovery.validate(NAME_STRING, {"data": {"name": 1, "extra": True}})
        self.assertEqual(issues, [
            {
                "path": "$.data",
                "validator": "additionalProperties",
                "message": "Additional properties are not allowed ('extra' was unexpected)",
            },
            {"path": "$.data.name", "validator": "type", "message": "1 is not of type 'string'"},
        ])
        self.assertEqual(self.discovery.validate(NAME_STRING, {"data": {"name": "a"}}), [])

    def test_validate_array_paths_and_long_messages(self) -> None:
        schema = {"type": "array", "items": {"type": "integer"}}
        issues = self.discovery.validate(schema, [1, "x" * 1000])
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["path"], "$[1]")
        self.assertTrue(issues[0]["message"].endswith(CUT_MARKER))
        self.assertEqual(len(issues[0]["message"]), 300 + len(CUT_MARKER))

    def test_check_schema(self) -> None:
        self.assertEqual(self.discovery.check_schema(NAME_STRING), [])
        self.assertEqual(self.discovery.check_schema(NAME_ANY), [])
        self.assertEqual(self.discovery.check_schema(NAME_OPEN), [
            'The object at #/properties/data needs "additionalProperties": false.',
        ])
        self.assertEqual(self.discovery.check_schema({}), ["The schema at # accepts any value. Give it a type."])
        problems = self.discovery.check_schema({"type": "objekt"})
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("The schema is not a valid JSON Schema"))

    def test_check_schema_nested(self) -> None:
        schema = {
            "type": "object", "additionalProperties": False,
            "$defs": {"tag": {"type": "string"}},
            "properties": {
                "tags": {"type": "array", "items": {}},
                "links": {"type": "array", "items": {"$ref": "#/$defs/tag"}},
                "parts": {"anyOf": [{"type": "null"}, {"type": "object", "properties": {}}]},
                "anything": True,
            },
        }
        self.assertEqual(self.discovery.check_schema(schema), [
            'The schema at # uses "$defs". Write nested schemas inline.',
            "The schema at #/properties/tags/items accepts any value. Give it a type.",
            "The schema at #/properties/links/items accepts any value. Give it a type.",
            'The schema at #/properties/links/items uses "$ref". Write nested schemas inline.',
            'The object at #/properties/parts/anyOf/1 needs "additionalProperties": false.',
            "The schema at #/properties/anything is true, which accepts any value. Give it a type.",
        ])


class SchemaDiscoveryTests(TestCase):

    def setUp(self) -> None:
        self.transformer = TransformProcessor({"objective": {"@": "$.documents", "data": "$"}})
        FakeSchemaPromptResource.script()

    def discover(self, pages: list[list[Any]], **config: Any) -> DiscoveryReport:
        discovery = SchemaDiscovery({"schema": "test", "prompt_resource": FakeSchemaPromptResource, **config})
        return discovery.discover(FakeDocumentsResource(pages), self.transformer)

    def test_first_version_and_valid_documents(self) -> None:
        FakeSchemaPromptResource.script(NAME_STRING)
        report = self.discover([[{"name": "a"}, {"name": "b"}], [{"name": "c"}]])
        self.assertEqual(report, DiscoveryReport(
            schema="test", documents_seen=3, documents_valid=2, versions_created=1, rejections=0,
            prompts_sent=1, prompts_from_storage=0, tokens={"prompt": 100, "completion": 10, "total": 110},
        ))
        version = DatasetSchema.objects.get(name="test").versions.get()
        self.assertEqual(version.number, 1)
        self.assertEqual(version.json_schema, NAME_STRING)
        self.assertEqual(version.anomaly, {"data": {"name": "a"}})
        self.assertEqual(version.errors[0]["validator"], "additionalProperties")
        self.assertEqual(version.explanation, "Fake answer 1")
        self.assertEqual(version.reconcile_rounds, 0)

        prompt = FakeSchemaPromptResource.prompts[0]
        self.assertEqual(prompt["template"], "update_schema.json.tpl")
        self.assertEqual(prompt["options"], {"effort": "high"})
        self.assertEqual(prompt["context"]["schema"], json.dumps(EMPTY_SCHEMA, sort_keys=True, indent=2))
        self.assertEqual(json.loads(prompt["context"]["document"]), {"data": {"name": "a"}})

    def test_new_version_has_to_accept_earlier_anomalies(self) -> None:
        FakeSchemaPromptResource.script(NAME_STRING, NAME_INTEGER, NAME_ANY)
        report = self.discover([[{"name": "a"}, {"name": 1}]])
        self.assertEqual(report.versions_created, 2)
        self.assertEqual(report.prompts_sent, 3)
        version = DatasetSchema.objects.get(name="test").versions.get(number=2)
        self.assertEqual(version.json_schema, NAME_ANY)
        self.assertEqual(version.reconcile_rounds, 1)
        self.assertEqual(version.anomaly, {"data": {"name": 1}})
        self.assertEqual(version.explanation, "Fake answer 2\nFake answer 3")

        prompt = FakeSchemaPromptResource.prompts[2]
        self.assertEqual(prompt["template"], "reconcile_schema.json.tpl")
        self.assertEqual(json.loads(prompt["context"]["candidate"]), NAME_INTEGER)
        failures = json.loads(prompt["context"]["failures"])
        self.assertEqual([failure["source"] for failure in failures], ["the anomaly of version 1"])

    def test_new_version_has_to_accept_earlier_valid_documents(self) -> None:
        FakeSchemaPromptResource.script(NAME_STRING, NAME_ANY_REQUIRED, NAME_ANY)
        report = self.discover([[{"name": "a"}, {}, {"name": 1}]])
        self.assertEqual(report.versions_created, 2)
        self.assertEqual(report.documents_valid, 1)
        failures = json.loads(FakeSchemaPromptResource.prompts[2]["context"]["failures"])
        self.assertEqual([failure["source"] for failure in failures], ["an earlier document that was valid"])
        self.assertEqual(DatasetSchema.objects.get(name="test").versions.get(number=2).json_schema, NAME_ANY)

    def test_rejection_after_max_rounds(self) -> None:
        FakeSchemaPromptResource.script(NAME_INTEGER, NAME_INTEGER, NAME_INTEGER, NAME_INTEGER, NAME_STRING)
        report = self.discover([[{"name": "a"}, {"name": "b"}]])
        self.assertEqual(report.rejections, 1)
        self.assertEqual(report.versions_created, 1)
        self.assertEqual(report.prompts_sent, 5)
        rejection = DatasetSchemaRejection.objects.get()
        self.assertIsNone(rejection.based_on)
        self.assertEqual(rejection.document, {"data": {"name": "a"}})
        self.assertEqual(rejection.candidate, NAME_INTEGER)
        self.assertEqual(rejection.failures["problems"], [])
        self.assertEqual([failure["source"] for failure in rejection.failures["documents"]], ["the new document"])
        # The next document still gets a chance against the schema from before the rejection
        version = DatasetSchema.objects.get(name="test").versions.get()
        self.assertEqual(version.anomaly, {"data": {"name": "b"}})

    def test_progress_after_every_document(self) -> None:
        FakeSchemaPromptResource.script(NAME_INTEGER, NAME_INTEGER, NAME_INTEGER, NAME_INTEGER, NAME_STRING)
        calls: list[tuple[int, int, int, int]] = []

        def progress(report: DiscoveryReport) -> None:
            calls.append((report.documents_seen, report.documents_valid, report.versions_created, report.rejections))

        discovery = SchemaDiscovery({"schema": "test", "prompt_resource": FakeSchemaPromptResource})
        pages = [[{"name": "a"}, {"name": "b"}], [{"name": "c"}]]
        discovery.discover(FakeDocumentsResource(pages), self.transformer, progress=progress)
        # A rejection, a new version and a valid document each report once, after the outcome is counted
        self.assertEqual(calls, [(1, 0, 0, 1), (2, 0, 1, 1), (3, 1, 1, 1)])

    def test_invalid_json_answer(self) -> None:
        FakeSchemaPromptResource.script("{not json", NAME_STRING)
        report = self.discover([[{"name": "a"}]])
        self.assertEqual(report.versions_created, 1)
        context = FakeSchemaPromptResource.prompts[1]["context"]
        self.assertIn("not valid JSON", context["problems"])
        self.assertEqual(json.loads(context["candidate"]), EMPTY_SCHEMA, "Without a candidate the schema is the base")
        self.assertEqual(DatasetSchema.objects.get(name="test").versions.get().reconcile_rounds, 1)

    def test_open_object_gets_refused(self) -> None:
        FakeSchemaPromptResource.script(NAME_OPEN, NAME_STRING)
        report = self.discover([[{"name": "a"}]])
        self.assertEqual(report.versions_created, 1)
        problems = json.loads(FakeSchemaPromptResource.prompts[1]["context"]["problems"])
        self.assertEqual(problems, ['The object at #/properties/data needs "additionalProperties": false.'])
        self.assertEqual(DatasetSchema.objects.get(name="test").versions.get().json_schema, NAME_STRING)

    def test_unsuccessful_answers_lead_to_rejection(self) -> None:
        FakeSchemaPromptResource.script(None, None, None, None)
        report = self.discover([[{"name": "a"}]])
        self.assertEqual(report.rejections, 1)
        self.assertEqual(report.tokens["total"], 0)
        rejection = DatasetSchemaRejection.objects.get()
        self.assertIsNone(rejection.candidate)
        self.assertEqual(len(rejection.failures["problems"]), 1)
        self.assertIn("no usable answer", rejection.failures["problems"][0])

    def test_long_strings_get_cut_in_prompts(self) -> None:
        FakeSchemaPromptResource.script(NAME_STRING)
        self.discover([[{"name": "x" * 500}]])
        document = json.loads(FakeSchemaPromptResource.prompts[0]["context"]["document"])
        self.assertEqual(document, {"data": {"name": "x" * 200 + CUT_MARKER}})
        version = DatasetSchema.objects.get(name="test").versions.get()
        self.assertEqual(version.anomaly, {"data": {"name": "x" * 500}}, "Stored anomalies are complete")

    def test_rerun_continues_from_latest_version(self) -> None:
        FakeSchemaPromptResource.script(NAME_STRING)
        self.discover([[{"name": "a"}]])
        FakeSchemaPromptResource.script(NAME_ANY)
        report = self.discover([[{"name": "b"}, {"name": 1}]])
        self.assertEqual(report.documents_valid, 1)
        self.assertEqual(report.versions_created, 1)
        self.assertEqual(report.prompts_sent, 1)
        versions = DatasetSchema.objects.get(name="test").versions.all()
        self.assertEqual([version.number for version in versions], [1, 2])
        self.assertEqual(json.loads(FakeSchemaPromptResource.prompts[0]["context"]["schema"]), NAME_STRING)

    def test_max_documents(self) -> None:
        FakeSchemaPromptResource.script(NAME_STRING)
        report = self.discover([[{"name": "a"}], [{"name": "b"}], [{"name": 1}]], max_documents=2)
        self.assertEqual(report.documents_seen, 2)
        self.assertEqual(report.versions_created, 1)
