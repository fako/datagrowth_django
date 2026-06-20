from datetime import timedelta
from http.cookies import SimpleCookie
from typing import Any, ClassVar

from django.conf import settings
from pydantic import Field, SecretStr, ValidationError

from datagrowth.exceptions import DGHttpNoAuthentication, DGSessionInputRequired
from datagrowth.registry import Tag
from datagrowth.resources import (
    HttpMethod,
    HttpResource,
    HttpSignature,
    SensitiveHttpInputsValidator,
    SessionResource,
)
from datagrowth.resources.base import Result
from datagrowth.resources.http.extractors.requests import RequestsExtractor
from datagrowth.resources.protocols import ResourceProtocol
from datagrowth.resources.session.pydantic import ResourceStep, Session
from datagrowth.signatures import DataMode, DataPart, InputsValidator


class AdminLoginInputs(SensitiveHttpInputsValidator):
    SENSITIVE_NAMES = ("password",)

    username: str | None = Field(default=None, min_length=1, description="Django admin username")
    password: SecretStr | None = Field(default=None, description="Django admin password")
    csrfmiddlewaretoken: str | None = None
    cookie_header: str | None = None
    next: str = "/admin/auth/user/"


class AdminLoginResource(HttpResource):
    NAMESPACE = Tag(category="namespace", value="admin_login")
    URI_TEMPLATE: ClassVar[str] = ""
    INPUTS_VALIDATOR = AdminLoginInputs
    MODE = DataMode.MULTIPART

    def headers(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        headers = super().headers(*args, **kwargs)
        method = self._method_from_inputs(args, kwargs)
        if method == HttpMethod.POST:
            cookie_header = kwargs.get("cookie_header")
            if cookie_header:
                headers["Cookie"] = str(cookie_header)
            headers["Referer"] = self.URI_TEMPLATE
        return headers

    def data(self, **kwargs: Any) -> list[DataPart]:
        self._validate_post_data(kwargs)
        password = kwargs["password"]
        if isinstance(password, SecretStr):
            password = password.get_secret_value()
        return [
            DataPart(name="csrfmiddlewaretoken", content=str(kwargs["csrfmiddlewaretoken"])),
            DataPart(name="username", content=str(kwargs["username"])),
            DataPart(name="password", content=str(password)),
            DataPart(name="next", content=str(kwargs.get("next") or "/admin/auth/user/")),
        ]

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

    def _method_from_inputs(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> HttpMethod:
        method = kwargs.get("method") or (args[0] if args else None) or self.config.get("method", None) or self.METHOD
        return HttpMethod(method)

    def _validate_post_data(self, kwargs: dict[str, Any]) -> None:
        errors = []
        for name in ("username", "password", "csrfmiddlewaretoken", "cookie_header"):
            value = kwargs.get(name)
            if isinstance(value, SecretStr):
                value = value.get_secret_value()
            if value:
                continue
            errors.append(
                {
                    "type": "missing",
                    "loc": (name,),
                    "input": kwargs,
                }
            )
        if errors:
            raise ValidationError.from_exception_data(self.INPUTS_VALIDATOR.__name__, errors)

    def _validation_error(self, message: str) -> ValidationError:
        return ValidationError.from_exception_data(
            self.INPUTS_VALIDATOR.__name__,
            [
                {
                    "type": "value_error",
                    "loc": ("password",),
                    "input": "",
                    "ctx": {"error": ValueError(message)},
                }
            ],
        )


class AdminUserListInputs(InputsValidator):
    page: int = Field(ge=1)


class AdminUserListResource(HttpResource):
    URI_TEMPLATE: ClassVar[str] = ""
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
        ResourceStep(name="Admin login page", resource=AdminLoginResource, configuration={"method": "get"}),
        ResourceStep(name="Admin login submit", resource=AdminLoginResource, configuration={"method": "post"}),
    ]
    main: AdminUserListResource = Field(default_factory=AdminUserListResource)

    def prepare_session_step_inputs(
        self,
        step: ResourceStep,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        if step.identity != "admin_login_submit":
            return args, kwargs
        step_kwargs = dict(kwargs)
        step_kwargs["csrfmiddlewaretoken"] = self.session.parameters.get("csrfmiddlewaretoken")
        step_kwargs["cookie_header"] = self.session.headers.get("Cookie")
        step_kwargs["next"] = self.session.parameters.get("next", "/admin/auth/user/")
        return args, step_kwargs

    def admin_login_page_update_session(
        self,
        resource: AdminLoginResource,
        session: Session,
    ) -> None:
        _, document = resource.content
        csrf_input = document.select_one("input[name=csrfmiddlewaretoken]") if document is not None else None
        if csrf_input is None or not csrf_input.get("value"):
            raise RuntimeError("Django admin login page did not contain a CSRF token.")
        initial_cookies = _cookies_from_headers(resource.result.head if resource.result else {})
        cookie_header = _cookie_header(initial_cookies)
        if cookie_header:
            session.headers["Cookie"] = cookie_header
        session.parameters["csrfmiddlewaretoken"] = str(csrf_input["value"])
        session.parameters["next"] = "/admin/auth/user/"

    def admin_login_submit_update_session(
        self,
        resource: AdminLoginResource,
        session: Session,
    ) -> None:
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
