from collections import Counter
from typing import Any


def aggregate_admin_user_pages(pages: list[Any]) -> dict[str, Any]:
    emails: list[str] = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("emails"), list):
            raise ValueError("Admin user result page has an invalid shape.")
        emails.extend(str(email).strip() for email in page["emails"])

    non_blank = [email for email in emails if email]
    tlds: Counter[str] = Counter()
    for email in non_blank:
        if "@" not in email:
            continue
        domain = email.rsplit("@", 1)[1].lower().rstrip(".")
        if not domain:
            continue
        tlds[domain.rsplit(".", 1)[-1]] += 1

    return {
        "total_users": len(emails),
        "users_with_email": len(non_blank),
        "users_without_email": len(emails) - len(non_blank),
        "tld_counts": dict(sorted(tlds.items())),
    }
