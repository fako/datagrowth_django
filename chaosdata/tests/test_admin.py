import json

from django.contrib.auth import get_user_model
from django.test import TestCase

from chaosdata.models import ChaosdataResourceStorage


class ResourceStorageAdminTests(TestCase):

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = get_user_model().objects.create_superuser("admin", "admin@example.com", "admin-password")
        cls.row = ChaosdataResourceStorage.objects.create(
            hash="12345",
            type="resource:schemadiscoverypromptresource",
            signature={
                "uri": "api.anthropic.com/v1/messages",
                "data": {"model": "claude-haiku-5-5", "messages": [{"role": "user", "content": "Grow Tom & Jerry's schema"}]},
            },
            result={
                "content_type": "application/json",
                "head": {},
                "body": json.dumps({
                    "content": [{"type": "text", "text": json.dumps({"json_schema": "{}", "explanation": "Grown"})}],
                }),
                "body_encoding": "text",
                "errors": None,
            },
            status=200,
        )

    def setUp(self) -> None:
        self.client.force_login(self.admin)

    def test_list(self) -> None:
        url = "/admin/chaosdata/chaosdataresourcestorage/"
        response = self.client.get(url)
        self.assertContains(response, "api.anthropic.com/v1/messages")
        response = self.client.get(url, {"type": "resource:schemadiscoverypromptresource"})
        self.assertContains(response, "api.anthropic.com/v1/messages")
        response = self.client.get(url, {"q": "anthropic"})
        self.assertContains(response, "api.anthropic.com/v1/messages")
        response = self.client.get(url, {"q": "openai"})
        self.assertNotContains(response, "api.anthropic.com/v1/messages")

    def test_detail_shows_prompt_and_answer(self) -> None:
        response = self.client.get(f"/admin/chaosdata/chaosdataresourcestorage/{self.row.pk}/change/")
        self.assertContains(response, "Grow Tom &amp; Jerry&#x27;s schema")
        self.assertContains(response, "&quot;explanation&quot;: &quot;Grown&quot;")
        self.assertNotContains(response, 'name="_save"', msg_prefix="Rows are read-only")

    def test_delete(self) -> None:
        response = self.client.post(f"/admin/chaosdata/chaosdataresourcestorage/{self.row.pk}/delete/", {"post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ChaosdataResourceStorage.objects.exists())
