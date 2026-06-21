import os
from datetime import timedelta
from http.cookies import SimpleCookie
from typing import Any, ClassVar

from django.conf import settings
from pydantic import Field, ValidationError

from datagrowth.exceptions import DGHttpNoAuthentication, DGSessionInputRequired
from datagrowth.resources import (
    HttpMethod,
    HttpResource,
    HttpSignature,
    SessionResource,
)
from datagrowth.resources.base import Result
from datagrowth.resources.http.extractors.requests import RequestsExtractor
from datagrowth.resources.protocols import ResourceProtocol
from datagrowth.resources.session.pydantic import ResourceStep, Session
from datagrowth.signatures import InputsValidator


WORKFLOWS_ADMIN_BASE_URL = os.environ.get(
    "WORKFLOWS_ADMIN_BASE_URL",
    "http://datagrowth-django.localhost:7000",
).rstrip("/")


class AdminLoginInputs(InputsValidator):
    SENSITIVE_NAMES = ("password",)

    username: str = Field(min_length=1, description="Django admin username")
    password: str = Field(
        description="Django admin password",
        json_schema_extra={"format": "password", "writeOnly": True},
    )


class AdminLoginSubmitInputs(AdminLoginInputs):
    csrfmiddlewaretoken: str = Field(json_schema_extra={"hidden": True})
    cookie_header: str = Field(json_schema_extra={"hidden": True})
    next: str = Field(default="/admin/auth/user/", json_schema_extra={"hidden": True})


class AdminLoginResource(HttpResource):
    URI_TEMPLATE: ClassVar[str] = f"{WORKFLOWS_ADMIN_BASE_URL}/admin/login/"

    def update(self, other: ResourceProtocol) -> None:
        super().update(other)
        if self.signature is None or self.signature.method != HttpMethod.POST or self.result is None:
            return
        if self.status >= 400:
            return

        _, document = self.content
        if document is not None and document.select_one("form#login-form") is not None:
            self._mark_login_failed("Invalid admin username or password.")
            return

        if settings.SESSION_COOKIE_NAME not in self.final_cookies():
            self._mark_login_failed("Admin login did not establish a session.")

    def handle_errors(self) -> None:
        if self.signature and self.signature.method == HttpMethod.POST and self.status == 403:
            error = self._validation_error(self.result.errors if self.result else "Invalid admin username or password.")
            raise DGSessionInputRequired("Missing or invalid inputs for admin login.", resource=self) from error
        return super().handle_errors()

    def final_cookies(self) -> dict[str, str]:
        if not isinstance(self.extractor, RequestsExtractor):
            raise TypeError("Admin login requires Datagrowth's RequestsExtractor.")
        return self.extractor._session.cookies.get_dict()

    def _mark_login_failed(self, message: str) -> None:
        assert self.result is not None
        self.status = 403
        self.result = Result(
            content_type=self.result.content_type,
            head=self.result.head,
            body=self.result.body,
            errors=message,
        )

    def _validation_error(self, message: str) -> ValidationError:
        return ValidationError.from_exception_data(
            AdminLoginInputs.__name__,
            [
                {
                    "type": "value_error",
                    "loc": ("password",),
                    "input": "",
                    "ctx": {"error": ValueError(message)},
                }
            ],
        )


class AdminLoginCsrfResource(AdminLoginResource):
    INPUTS_VALIDATOR = InputsValidator
    METHOD = HttpMethod.GET


class AdminLoginSubmitResource(AdminLoginResource):
    INPUTS_VALIDATOR = AdminLoginSubmitInputs
    METHOD = HttpMethod.POST

    def headers(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        headers = super().headers(*args, **kwargs)
        headers["Cookie"] = str(kwargs["cookie_header"])
        headers["Referer"] = self.URI_TEMPLATE
        return headers

    def data(self, **kwargs: Any) -> dict[str, str]:
        return {
            "csrfmiddlewaretoken": str(kwargs["csrfmiddlewaretoken"]),
            "username": str(kwargs["username"]),
            "next": str(kwargs.get("next") or "/admin/auth/user/"),
        }


class AdminUserListInputs(InputsValidator):
    page: int = Field(ge=1)


class AdminUserListResource(HttpResource):
    URI_TEMPLATE: ClassVar[str] = f"{WORKFLOWS_ADMIN_BASE_URL}/admin/auth/user/?p={{page}}"
    INPUTS_VALIDATOR = AdminUserListInputs

    @property
    def success(self) -> bool:
        if not super().success:
            return False
        _, document = super().content
        return document.select_one("#result_list") is not None

    @property
    def content(self) -> tuple[str | None, Any]:
        content_type, document = super().content
        if document is None:
            return content_type, None
        emails = []
        for cell in document.select("#result_list tbody tr td.field-email"):
            value = cell.get_text(strip=True)
            emails.append("" if value == "-" else value)
        current_page = 1
        if self.signature is not None:
            current_page = int(self.signature.kwargs.get("page", 1))
        page_numbers = []
        for link in document.select(".paginator a[href]"):
            href = link.get("href", "")
            if "p=" not in href:
                continue
            try:
                page_numbers.append(int(href.split("p=", 1)[1].split("&", 1)[0]))
            except ValueError:
                continue
        next_page = min((page for page in page_numbers if page > current_page), default=None)
        return "application/json", {"emails": emails, "next_page": next_page}

    def handle_errors(self) -> None:
        super().handle_errors()
        if not self.success:
            raise DGHttpNoAuthentication(
                "Admin user list was not available with the current session.",
                resource=self,
            )

    def next(self):
        _, data = self.content
        next_page = data.get("next_page") if isinstance(data, dict) else None
        if next_page is None:
            return None
        resource = self.__class__(config=self.config)
        resource.signature = resource.prepare_extract(page=next_page)
        return resource


class AdminUserStatsSessionResource(SessionResource[AdminUserListResource, HttpSignature]):
    SESSION_STEPS = [
        ResourceStep(
            name="Admin login CSRF",
            identity="csrf",
            resource=AdminLoginCsrfResource,
        ),
        ResourceStep(
            name="Admin login submit",
            identity="submit",
            resource=AdminLoginSubmitResource,
        ),
    ]
    main: AdminUserListResource = Field(default_factory=AdminUserListResource)

    def prepare_session_step_inputs(self, step: ResourceStep, args: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[tuple[Any, ...], dict[str, Any]]:
        if step.identity != "submit":
            return args, kwargs
        return args, {
            **kwargs,
            "csrfmiddlewaretoken": self.session.parameters.get("csrfmiddlewaretoken"),
            "cookie_header": self.session.parameters.get("cookie_header"),
            "next": self.session.parameters.get("next", "/admin/auth/user/"),
        }

    def csrf_update_session(self, resource: AdminLoginCsrfResource, session: Session) -> None:
        _, document = resource.content
        csrf_input = document.select_one("input[name=csrfmiddlewaretoken]") if document is not None else None
        if csrf_input is None or not csrf_input.get("value"):
            raise RuntimeError("Django admin login page did not contain a CSRF token.")
        initial_cookies = _cookies_from_headers(resource.result.head if resource.result else {})
        cookie_header = _cookie_header(initial_cookies)
        if cookie_header:
            session.headers["Cookie"] = cookie_header
            session.parameters["cookie_header"] = cookie_header
        session.parameters["csrfmiddlewaretoken"] = str(csrf_input["value"])
        session.parameters["next"] = "/admin/auth/user/"

    def submit_update_session(self, resource: AdminLoginSubmitResource, session: Session) -> None:
        session.headers["Cookie"] = _cookie_header(resource.final_cookies())
        session.is_ready = True
        session.expire_at = resource.purge_at or None
        if session.expire_at is None:
            from django.utils import timezone

            session.expire_at = timezone.now() + timedelta(hours=1)

    def prepare_main_signature(self, signature: HttpSignature) -> HttpSignature:
        headers = dict(signature.headers)
        headers.update(self.session.headers)
        return signature.model_copy(update={"headers": headers})


def _cookies_from_headers(headers: dict[str, str]) -> dict[str, str]:
    cookie = SimpleCookie()
    cookie.load(headers.get("set-cookie", ""))
    return {name: morsel.value for name, morsel in cookie.items()}


def _cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{name}={value}" for name, value in cookies.items())
