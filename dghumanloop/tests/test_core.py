import json
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from pydantic import BaseModel, Field, SecretStr

from datagrowth.registry import DATAGROWTH_REGISTRY, Tag

from dghumanloop.models import HumanLoopRun
from dghumanloop.registry import SessionWorkflow, WorkflowRegistry, register_session_workflow
from dghumanloop.schema import form_fields, public_json_schema
from dghumanloop.services import claim_result, completion_url, create_run, respond_to_run

from .fakes import FakeSessionResource


class SchemaExample(BaseModel):
    username: str = Field(description="Account name")
    password: SecretStr
    enabled: bool = True
    count: int | None = None
    color: str = Field(default="red", json_schema_extra={"enum": ["red", "blue"]})


class RegistryTests(TestCase):
    def test_idempotent_registration_and_conflict_detection(self):
        registry = WorkflowRegistry()
        workflow = SessionWorkflow(
            slug="example",
            title="Example",
            resource_tag=Tag(category="resource", value="example"),
            completion_url_name="workflows:index",
        )
        self.assertEqual(registry.register(workflow), workflow)
        self.assertEqual(registry.register(workflow), workflow)
        with self.assertRaises(ValueError):
            registry.register(
                SessionWorkflow(
                    slug="example",
                    title="Different",
                    resource_tag=workflow.resource_tag,
                    completion_url_name=workflow.completion_url_name,
                )
            )


class SchemaTests(TestCase):
    def test_schema_is_generic_and_marks_secrets(self):
        schema = public_json_schema(SchemaExample)
        fields = {field["name"]: field for field in form_fields(schema)}
        self.assertNotIn("args", schema["properties"])
        self.assertEqual(
            schema["field_order"],
            ["username", "password", "enabled", "count", "color"],
        )
        self.assertEqual(
            [field["name"] for field in form_fields(schema)],
            schema["field_order"],
        )
        self.assertEqual(fields["password"]["input_type"], "password")
        self.assertEqual(fields["enabled"]["input_type"], "checkbox")
        self.assertEqual(fields["count"]["input_type"], "number")
        self.assertEqual(fields["color"]["enum"], ["red", "blue"])

    def test_field_order_survives_json_round_trip(self):

        schema = public_json_schema(SchemaExample)
        reloaded = json.loads(json.dumps(schema))
        reloaded["properties"] = {
            name: reloaded["properties"][name]
            for name in reversed(reloaded["field_order"])
        }
        self.assertEqual(
            [field["name"] for field in form_fields(reloaded)],
            schema["field_order"],
        )


@override_settings(
    HUMANLOOP_ENCRYPTION_KEY="8KU0xQ1NNvb4pOXeLPVFtKmArJmHciZC9eKkmHrO7BA=",
)
class HumanLoopServiceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tag = Tag(category="resource", value="fake_session_test")
        DATAGROWTH_REGISTRY.register_resource(cls.tag, FakeSessionResource)
        register_session_workflow(
            slug="fake-session-test",
            title="Fake session",
            resource_tag=cls.tag,
            completion_url_name="workflows:admin-user-stats-complete",
        )

    def setUp(self):
        self.user = get_user_model().objects.create_user("owner", password="password")

    def test_pause_resume_encrypt_and_claim(self):
        run = create_run(
            workflow_slug="fake-session-test",
            owner=self.user,
            inputs={"page": 0},
        )
        self.assertEqual(run.status, HumanLoopRun.Status.INPUT_REQUIRED)
        self.assertIn("password", run.current_schema["properties"])
        self.assertEqual(run.errors, {})

        run = respond_to_run(
            run=run,
            response={"username": "owner", "password": "correct-password"},
        )
        self.assertEqual(run.status, HumanLoopRun.Status.COMPLETED, run.failure_message)
        self.assertNotIn(b"correct-password", bytes(run.encrypted_payload))
        self.assertNotIn("correct-password", str(run.get_payload()))
        self.assertEqual(
            [page["page"] for page in run.get_payload()["pages"]],
            [0, 1],
        )

        token = completion_url(run).split("token=", 1)[1]
        claimed_run, pages = claim_result(token=token, owner=self.user)
        self.assertEqual(len(pages), 2)
        self.assertEqual(claimed_run.status, HumanLoopRun.Status.CONSUMED)
        self.assertEqual(claimed_run.encrypted_payload, b"")
        claimed_run, pages = claim_result(token=token, owner=self.user)
        self.assertEqual(claimed_run.status, HumanLoopRun.Status.CONSUMED)
        self.assertEqual(pages, [])

    def test_invalid_response_keeps_run_at_input(self):
        run = create_run(
            workflow_slug="fake-session-test",
            owner=self.user,
            inputs={"page": 0},
        )
        run = respond_to_run(
            run=run,
            response={"username": "owner", "password": "wrong"},
        )
        self.assertEqual(run.status, HumanLoopRun.Status.INPUT_REQUIRED)
        self.assertIn("password", run.errors)

    def test_run_detail_shows_errors_only_after_submission(self):
        run = create_run(
            workflow_slug="fake-session-test",
            owner=self.user,
            inputs={"page": 0},
        )
        self.client.force_login(self.user)

        response = self.client.get(f"/human-loop/runs/{run.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'class="error"')

        response = self.client.post(
            f"/human-loop/runs/{run.pk}/",
            {"username": "", "password": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="error"')

    def test_run_detail_hides_stale_errors_on_get(self):
        run = create_run(
            workflow_slug="fake-session-test",
            owner=self.user,
            inputs={"page": 0},
        )
        run = respond_to_run(
            run=run,
            response={"username": "owner", "password": "wrong"},
        )
        self.assertIn("password", run.errors)
        self.client.force_login(self.user)

        response = self.client.get(f"/human-loop/runs/{run.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'class="error"')

    def test_payload_is_not_readable_with_another_key(self):
        run = HumanLoopRun(workflow_slug="example", owner=self.user)
        run.set_payload({"secret": "value"})
        with override_settings(
            HUMANLOOP_ENCRYPTION_KEY="oxZrWbcH9YgK8L8A_S9WcaZ0XfMpe0ySyoQAKklwEmA="
        ):
            with self.assertRaises(ValueError):
                run.get_payload()

    def test_another_user_cannot_open_or_claim_a_run(self):
        other = get_user_model().objects.create_user("other", password="password")
        run = create_run(
            workflow_slug="fake-session-test",
            owner=self.user,
            inputs={"page": 0},
        )
        self.client.force_login(other)
        response = self.client.get(f"/human-loop/runs/{run.pk}/")
        self.assertEqual(response.status_code, 404)

        run = respond_to_run(
            run=run,
            response={"username": "owner", "password": "correct-password"},
        )
        token = completion_url(run).split("token=", 1)[1]
        with self.assertRaises(PermissionError):
            claim_result(token=token, owner=other)
