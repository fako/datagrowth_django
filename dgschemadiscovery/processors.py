import json
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from django.db import transaction
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import ValidationError

from datagrowth.configuration import ConfigurationProperty, register_defaults
from datagrowth.processors.base import Processor
from datagrowth.processors.input.transform import TransformProcessor
from datagrowth.resources.prompt.pydantic import PromptErrorCodes
from datagrowth.resources.protocols import ResourceProtocol

from .models import EMPTY_SCHEMA, DatasetSchema, DatasetSchemaRejection, DatasetSchemaVersion
from .resources import SchemaDiscoveryPromptResource, SchemaProposal


CUT_MARKER = "[...cut]"

register_defaults("schema_discovery", {
    "prompt_resource": SchemaDiscoveryPromptResource,
    "prompt_options": {"effort": "high"},
    "max_reconcile_rounds": 3,
    "accepted_sample_size": 50,
    "max_documents": None,
    "max_failures_per_prompt": 20,
    "prompt_string_limit": 200,
    "issue_message_limit": 300,
})


@dataclass
class DiscoveryReport:
    schema: str
    documents_seen: int = 0
    documents_valid: int = 0
    versions_created: int = 0
    rejections: int = 0
    prompts_sent: int = 0
    prompts_from_storage: int = 0
    tokens: dict[str, int] = field(default_factory=lambda: {"prompt": 0, "completion": 0, "total": 0})


class SchemaDiscovery(Processor):
    """
    Discovers the JSON Schema of the documents that a TransformProcessor gets out of a Resource and its next pages.

    Discovery starts from a schema that only allows an empty object, or from the latest stored version.
    Every document that the schema rejects is an anomaly. The LLM writes a new version that accepts the anomaly,
    and that version has to accept all earlier anomalies too. Each accepted version gets stored.

    Configuration:
     * schema (required): the name of the DatasetSchema to grow
     * prompt_resource: the PromptResource class to ask, SchemaDiscoveryPromptResource by default
     * prompt_options: options for the prompt Resource, {"effort": "high"} by default
     * max_reconcile_rounds: how often a candidate may get corrected before the document is rejected
     * accepted_sample_size: how many valid documents to keep for checking that a new version doesn't narrow
     * max_documents: stops discovery after this many documents
     * max_failures_per_prompt, prompt_string_limit, issue_message_limit: limit the size of prompts

    SchemaDiscoveryPromptResource stores its responses with DjangoStorage. The project that runs discovery has to list
    "schemadiscoverypromptresource" in the DGRESOURCES of one of its ResourceStorageModels,
    otherwise loading or saving a response raises ImproperlyConfigured.
    HTTP errors and missing credentials of the prompt Resource are raised to the caller.
    A rerun continues where the last run stopped, and responses that were stored come out of storage.
    """

    config = ConfigurationProperty(namespace="schema_discovery")

    def discover(self, resource: ResourceProtocol, transformer: TransformProcessor,
                 progress: Callable[[DiscoveryReport], None] | None = None) -> DiscoveryReport:
        """
        Walks all pages of the resource and grows the schema with every document that doesn't fit.
        A resource that isn't extracted yet gets extracted. So do the resources that next() returns.
        The progress callable gets the report after every document that discovery is done with.
        """
        assert self.config.schema, "SchemaDiscovery needs the name of a DatasetSchema as schema configuration."
        report = DiscoveryReport(schema=self.config.schema)
        max_documents = self.config.max_documents

        # Continue from the latest version, or start with a schema that only allows an empty object
        dataset_schema, _ = DatasetSchema.objects.get_or_create(name=self.config.schema)
        latest = dataset_schema.versions.order_by("-number").first()
        schema = latest.json_schema if latest is not None else EMPTY_SCHEMA
        anomalies: list[tuple[int, Any]] = list(dataset_schema.versions.order_by("number").values_list("number", "anomaly"))
        accepted: deque[Any] = deque(maxlen=self.config.accepted_sample_size)

        current: ResourceProtocol | None = resource
        while current is not None:
            if getattr(current, "result", None) is None:
                current = current.extract()
            for document in transformer.transform_resource(current):
                if max_documents is not None and report.documents_seen >= max_documents:
                    return report
                report.documents_seen += 1

                # Documents that fit the schema only get remembered to check that new versions don't narrow
                issues = self.validate(schema, document)
                if not issues:
                    report.documents_valid += 1
                    accepted.append(document)
                    if progress is not None:
                        progress(report)
                    continue

                # Let the LLM grow the schema and store the outcome.
                # The lock makes sure that concurrent runs don't create the same version number.
                candidate, explanation, failures, rounds = self.evolve(
                    schema, document, issues, anomalies, list(accepted), report,
                )
                with transaction.atomic():
                    locked_schema = DatasetSchema.objects.select_for_update().get(pk=dataset_schema.pk)
                    latest = locked_schema.versions.order_by("-number").first()
                    if failures is not None:
                        DatasetSchemaRejection.objects.create(
                            dataset_schema=locked_schema,
                            based_on=latest,
                            document=document,
                            candidate=candidate,
                            failures=failures,
                        )
                    else:
                        number = latest.number + 1 if latest is not None else 1
                        DatasetSchemaVersion.objects.create(
                            dataset_schema=locked_schema,
                            number=number,
                            json_schema=candidate,
                            anomaly=document,
                            errors=issues,
                            explanation=explanation,
                            reconcile_rounds=rounds,
                        )
                        locked_schema.save(update_fields=["updated_at"])
                if failures is not None:
                    report.rejections += 1
                else:
                    report.versions_created += 1
                    schema = candidate
                    anomalies.append((number, document))
                if progress is not None:
                    progress(report)
            current = current.next()
        return report

    def evolve(self, schema: dict[str, Any], document: Any, issues: list[dict[str, str]],
               anomalies: list[tuple[int, Any]], accepted: list[Any],
               report: DiscoveryReport) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None, int]:
        """
        Asks the LLM for a schema that accepts the document and corrects that candidate until it also accepts
        all anomalies of earlier versions and the sample of valid documents.

        Returns the candidate, the explanations of the LLM (one line per answer that had one),
        the failures (None when the candidate is good) and the number of reconcile rounds that were needed.
        """
        max_rounds = self.config.max_reconcile_rounds
        max_failures = self.config.max_failures_per_prompt

        # Ask for a schema that accepts the document
        candidate, explanation, problems = self.prompt(
            "update_schema.json.tpl",
            {"schema": schema, "document": document, "issues": issues},
            report,
        )
        rounds = 0
        while True:
            # Check that the candidate is a valid and strict schema.
            # Documents only get validated against a candidate without problems,
            # because a broken schema can't validate reliably.
            if candidate is not None:
                problems = problems + self.check_schema(candidate)
            failures: list[dict[str, Any]] = []
            if candidate is not None and not problems:
                checks = [(f"the anomaly of version {number}", anomaly) for number, anomaly in anomalies]
                checks.append(("the new document", document))
                checks += [("an earlier document that was valid", valid_document) for valid_document in accepted]
                for source, checked_document in checks:
                    checked_issues = self.validate(candidate, checked_document)
                    if checked_issues:
                        failures.append({"source": source, "document": checked_document, "issues": checked_issues})
            if candidate is not None and not problems and not failures:
                return candidate, explanation, None, rounds

            # Give up after the last round. The failures are stored without their documents,
            # because those are the rejected document and stored anomalies or valid documents.
            if rounds >= max_rounds:
                return candidate, explanation, {
                    "problems": problems,
                    "documents": [{"source": failure["source"], "issues": failure["issues"]} for failure in failures],
                }, rounds

            # Ask for a correction of the candidate. When no candidate could be parsed the current schema is the base.
            rounds += 1
            correction, correction_explanation, problems = self.prompt(
                "reconcile_schema.json.tpl",
                {
                    "candidate": candidate if candidate is not None else schema,
                    "problems": problems,
                    "failures": failures[:max_failures],
                },
                report,
            )
            if correction is not None:
                candidate = correction
            if correction_explanation:
                explanation = f"{explanation}\n{correction_explanation}" if explanation else correction_explanation

    def prompt(self, template: str, context: dict[str, Any],
               report: DiscoveryReport) -> tuple[dict[str, Any] | None, str, list[str]]:
        """
        Sends one prompt and parses the schema in the answer.
        Returns the schema (None when there is no usable schema), the explanation and problems with the answer.
        """
        string_limit = self.config.prompt_string_limit

        # Values don't matter for the structure of documents, so long strings get cut to keep prompts small.
        def cut_strings(value: Any) -> Any:
            if isinstance(value, str) and len(value) > string_limit:
                return value[:string_limit] + CUT_MARKER
            if isinstance(value, dict):
                return {key: cut_strings(item) for key, item in value.items()}
            if isinstance(value, list):
                return [cut_strings(item) for item in value]
            return value

        # Sorted keys keep the prompt the same for the same input, which lets stored responses be found again
        prompt_context: dict[str, Any] = {"string_limit": string_limit, "cut_marker": CUT_MARKER}
        for key, value in context.items():
            if key in ("document", "failures"):
                value = cut_strings(value)
            prompt_context[key] = json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False)

        # Send the prompt, or load the stored response, and keep the response in storage
        prompt_resource = self.config.prompt_resource()
        resource = prompt_resource.extract(
            template, SchemaProposal, context=prompt_context, options=dict(self.config.prompt_options),
        )
        resource.close()
        report.prompts_sent += 1
        if resource is not prompt_resource:
            report.prompts_from_storage += 1
        if resource.status in (PromptErrorCodes.TEMPLATE_DOES_NOT_EXIST.value,
                               PromptErrorCodes.TEMPLATE_RENDER_ERROR.value):
            raise RuntimeError(f"SchemaDiscovery could not render '{template}': {resource.result.errors}")
        if not resource.success:
            errors = resource.result.errors if resource.result is not None else None
            return None, "", [f"The LLM gave no usable answer (status {resource.status}): {errors}"]
        if resource is prompt_resource and hasattr(resource, "get_token_usage"):
            usage = resource.get_token_usage()
            for key in report.tokens:
                report.tokens[key] += usage.get(key, 0)

        # Parse the answer, any problem with it counts as a failed round
        try:
            _, proposal = resource.content
        except ValidationError as exc:
            return None, "", [f"The answer doesn't have the requested structure: {exc}"]
        try:
            schema = json.loads(proposal.json_schema)
        except json.JSONDecodeError as exc:
            return None, proposal.explanation, [f"The json_schema in the answer is not valid JSON: {exc}"]
        if not isinstance(schema, dict):
            return None, proposal.explanation, [
                f"The json_schema in the answer should be a JSON object, but it is a {type(schema).__name__}."
            ]
        return schema, proposal.explanation, []

    def validate(self, schema: dict[str, Any], document: Any) -> list[dict[str, str]]:
        """
        Validates the document against the schema and returns the issues, sorted to keep prompts the same.
        Messages get cut, because jsonschema puts whole values into them.
        """
        message_limit = self.config.issue_message_limit
        issues = []
        for error in Draft202012Validator(schema).iter_errors(document):
            message = error.message
            if len(message) > message_limit:
                message = message[:message_limit] + CUT_MARKER
            path = "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in error.absolute_path)
            issues.append({"path": "$" + path, "validator": str(error.validator), "message": message})
        return sorted(issues, key=lambda issue: (issue["path"], issue["validator"], issue["message"]))

    def check_schema(self, schema: dict[str, Any]) -> list[str]:
        """
        Checks that the schema is a valid draft 2020-12 schema and that it stays strict:
        every object is closed, every subschema restricts its values, and nested schemas are written inline.
        """
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            return [f"The schema is not a valid JSON Schema: {exc.message}"]

        problems = []
        restricting_keywords = ("type", "anyOf", "oneOf", "allOf", "enum", "const", "not")
        single_subschema_keywords = (
            "items", "contains", "additionalItems", "unevaluatedItems", "propertyNames", "not", "if", "then", "else",
        )
        list_subschema_keywords = ("anyOf", "oneOf", "allOf", "prefixItems")
        stack: list[tuple[str, Any]] = [("#", schema)]
        while stack:
            path, node = stack.pop()
            if node is True:
                problems.append(f"The schema at {path} is true, which accepts any value. Give it a type.")
                continue
            if not isinstance(node, dict):
                continue

            # Check the node itself
            if not any(keyword in node for keyword in restricting_keywords):
                problems.append(f"The schema at {path} accepts any value. Give it a type.")
            types = node.get("type", [])
            types = [types] if isinstance(types, str) else types
            if ("object" in types or "properties" in node) and node.get("additionalProperties") is not False:
                problems.append(f'The object at {path} needs "additionalProperties": false.')
            for keyword in ("$ref", "$defs", "definitions"):
                if keyword in node:
                    problems.append(f'The schema at {path} uses "{keyword}". Write nested schemas inline.')

            # Continue with the subschemas, in reverse to check them in the order they are written
            subschemas: list[tuple[str, Any]] = []
            for name, subschema in node.get("properties", {}).items():
                subschemas.append((f"{path}/properties/{name}", subschema))
            for pattern, subschema in node.get("patternProperties", {}).items():
                subschemas.append((f"{path}/patternProperties/{pattern}", subschema))
            for keyword in single_subschema_keywords:
                if keyword in node:
                    subschemas.append((f"{path}/{keyword}", node[keyword]))
            for keyword in list_subschema_keywords:
                for index, subschema in enumerate(node.get(keyword, [])):
                    subschemas.append((f"{path}/{keyword}/{index}", subschema))
            stack.extend(reversed(subschemas))
        return problems
