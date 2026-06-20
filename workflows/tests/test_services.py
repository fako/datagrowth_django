from django.test import SimpleTestCase

from workflows.services import aggregate_admin_user_pages


class AggregateAdminUsersTests(SimpleTestCase):
    def test_counts_tlds_and_blank_addresses(self):
        result = aggregate_admin_user_pages(
            [
                {"emails": ["one@example.com", "", "two@example.NL"]},
                {"emails": ["local@service.io", "not-an-email"]},
            ]
        )
        self.assertEqual(result["total_users"], 5)
        self.assertEqual(result["users_with_email"], 4)
        self.assertEqual(result["users_without_email"], 1)
        self.assertEqual(result["tld_counts"], {"com": 1, "io": 1, "nl": 1})
