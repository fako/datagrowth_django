from django.contrib.auth import get_user_model
from django.test import Client, LiveServerTestCase, override_settings

from dghumanloop.models import HumanLoopRun
from workflows.models import AdminUserStatsModel
from workflows.resources import (
    AdminLoginResource,
    AdminUserListResource,
)


@override_settings(
    HUMANLOOP_ENCRYPTION_KEY="8KU0xQ1NNvb4pOXeLPVFtKmArJmHciZC9eKkmHrO7BA=",
    HUMANLOOP_MAX_PAGES=10,
)
class AdminUserStatsEndToEndTests(LiveServerTestCase):
    host = "127.0.0.1"
    port = 0

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        AdminLoginResource.URI_TEMPLATE = f"{cls.live_server_url}/admin/login/"
        AdminUserListResource.URI_TEMPLATE = f"{cls.live_server_url}/admin/auth/user/?p={{page}}"

    def setUp(self):
        user_model = get_user_model()
        self.admin = user_model.objects.create_superuser(
            username="admin",
            password="admin-password",
            email="admin@example.com",
        )
        users = []
        expected = {"com": 1, "io": 0, "nl": 0}
        blank_count = 0
        for index in range(105):
            if index % 11 == 0:
                email = ""
                blank_count += 1
            elif index % 2:
                email = f"user{index}@example.nl"
                expected["nl"] += 1
            else:
                email = f"user{index}@service.io"
                expected["io"] += 1
            users.append(user_model(username=f"user{index:03d}", email=email))
        user_model.objects.bulk_create(users)
        self.expected_tlds = expected
        self.expected_total = 106
        self.expected_without_email = blank_count

        self.client = Client()
        self.client.force_login(self.admin)

    def test_complete_admin_user_workflow(self):
        response = self.client.post("/admin-user-stats/start/")
        self.assertEqual(response.status_code, 302)
        run = HumanLoopRun.objects.get()
        self.assertEqual(run.status, HumanLoopRun.Status.INPUT_REQUIRED)

        response = self.client.get(response["Location"])
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertNotContains(response, "csrfmiddlewaretoken\" value=\"\"")

        response = self.client.post(
            response.request["PATH_INFO"],
            {"username": "admin", "password": "admin-password"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        run.refresh_from_db()
        self.assertEqual(
            run.status,
            HumanLoopRun.Status.CONSUMED,
            f"{run.failure_message}\n{run.get_payload().get('resource', {}).get('session')}\n"
            f"{run.get_payload().get('resource', {}).get('main', {}).get('signature')}\n"
            f"{run.get_payload().get('resource', {}).get('main', {}).get('result')}\n"
            f"{response.content.decode()}",
        )
        stats = AdminUserStatsModel.objects.get()
        self.assertNotIn("admin-password", str(run.get_payload()))
        self.assertEqual(stats.total_users, self.expected_total)
        self.assertEqual(stats.users_without_email, self.expected_without_email)
        self.assertEqual(stats.users_with_email, self.expected_total - self.expected_without_email)
        self.assertEqual(stats.tld_counts, self.expected_tlds)
        self.assertContains(response, f'id="total-users">{self.expected_total}</dd>')

    def test_bad_admin_credentials_return_to_generated_form(self):
        response = self.client.post("/admin-user-stats/start/")
        response = self.client.post(
            response["Location"],
            {"username": "admin", "password": "wrong-password"},
        )
        self.assertEqual(response.status_code, 200)
        run = HumanLoopRun.objects.get()
        self.assertEqual(run.status, HumanLoopRun.Status.INPUT_REQUIRED)
        self.assertContains(response, "Invalid admin username or password.")
        self.assertContains(response, 'type="password"')
        self.assertNotIn("wrong-password", str(run.get_payload()))
        resource = run.get_payload()["resource"]
        self.assertIn("admin_login_page", resource["session_steps_completed"])
        self.assertIn("admin_login_submit", resource["session_steps_completed"])
        self.assertFalse(resource["session_steps_completed"]["admin_login_submit"]["is_success"])
        self.assertFalse(AdminUserStatsModel.objects.exists())
