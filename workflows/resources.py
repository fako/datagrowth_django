import json
from datetime import timedelta
from http.cookies import SimpleCookie
from typing import Any, ClassVar

from django.conf import settings
from pydantic import Field, SecretStr, ValidationError

from datagrowth.exceptions import DGHttpNoAuthentication
from datagrowth.registry import Tag
from datagrowth.registry import DATAGROWTH_REGISTRY
from datagrowth.resources import (
    HttpMethod,
    HttpResource,
    HttpSignature,
    Resource,
    SessionResource,
)
from datagrowth.resources.base import Result
from datagrowth.resources.http.extractors.requests import RequestsExtractor
from datagrowth.resources.session.pydantic import ResourceStep, Session
from datagrowth.signatures import DataMode, DataPart, InputsValidator, Signature


class AdminLoginInputs(InputsValidator):
    username: str = Field(min_length=1, description="Django admin username")
    password: SecretStr = Field(description="Django admin password")


class AdminLoginPageResource(HttpResource):
    URI_TEMPLATE: ClassVar[str] = ""


class AdminLoginSubmitResource(HttpResource):
    URI_TEMPLATE: ClassVar[str] = ""
    METHOD = HttpMethod.POST
    MODE = DataMode.MULTIPART

    csrf_token: str
    cookie_header: str
    username: str
    password: str

    def headers(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        return {
            "Cookie": self.cookie_header,
            "Referer": self.URI_TEMPLATE,
        }

    def data(self, **kwargs: Any) -> list[DataPart]:
        return [
            DataPart(name="csrfmiddlewaretoken", content=self.csrf_token),
            DataPart(name="username", content=self.username),
            DataPart(name="password", content=self.password),
            DataPart(name="next", content="/admin/auth/user/"),
        ]


class AdminLoginResource(Resource[Signature]):
    NAMESPACE = Tag(category="namespace", value="admin_login")
    INPUTS_VALIDATOR = AdminLoginInputs

    def prepare_inputs(self, inputs: InputsValidator) -> Signature:
        username = str(inputs.get_argument("username"))
        return Signature(
            uri="admin-login",
            type=self.type.value,
            data={},
            args=(),
            kwargs={"username": username},
        )

    def extract(self, *args: Any, **kwargs: Any):
        inputs = self.INPUTS_VALIDATOR.from_inputs(*args, **kwargs)
        self.signature = self.prepare_inputs(inputs)

        extractor = DATAGROWTH_REGISTRY.get_extractor(Tag(category="extractor", value="requests"))
        if not isinstance(extractor, RequestsExtractor):
            raise TypeError("Admin login requires Datagrowth's RequestsExtractor.")

        login_page = AdminLoginPageResource()
        login_page._extractor = extractor
        login_page = login_page.extract()
        login_page.handle_errors()
        _, document = login_page.content
        csrf_input = document.select_one("input[name=csrfmiddlewaretoken]")
        if csrf_input is None or not csrf_input.get("value"):
            raise RuntimeError("Django admin login page did not contain a CSRF token.")

        initial_cookies = _cookies_from_headers(login_page.result.head if login_page.result else {})
        submit = AdminLoginSubmitResource(
            csrf_token=str(csrf_input["value"]),
            cookie_header=_cookie_header(initial_cookies),
            username=str(inputs.username),
            password=inputs.password.get_secret_value(),
        )
        submit._extractor = extractor
        submit = submit.extract()
        submit.handle_errors()
        _, submitted_document = submit.content

        if submitted_document.select_one("form#login-form") is not None:
            raise ValidationError.from_exception_data(
                self.INPUTS_VALIDATOR.__name__,
                [
                    {
                        "type": "value_error",
                        "loc": ("password",),
                        "input": "",
                        "ctx": {"error": ValueError("Invalid admin username or password.")},
                    }
                ],
            )

        final_cookies = extractor._session.cookies.get_dict()
        if settings.SESSION_COOKIE_NAME not in final_cookies:
            raise ValidationError.from_exception_data(
                self.INPUTS_VALIDATOR.__name__,
                [
                    {
                        "type": "value_error",
                        "loc": ("password",),
                        "input": "",
                        "ctx": {"error": ValueError("Admin login did not establish a session.")},
                    }
                ],
            )

        self.status = 200
        self.result = Result(
            content_type="application/json",
            body=json.dumps({"cookie_header": _cookie_header(final_cookies)}),
        )
        return self

    @property
    def success(self) -> bool:
        return self.status == 200

    @property
    def content(self) -> tuple[str | None, Any]:
        content_type, body = super().content
        return content_type, json.loads(body) if isinstance(body, str) else body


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
        ResourceStep(name="Admin login", resource=AdminLoginResource),
    ]
    main: AdminUserListResource = Field(default_factory=AdminUserListResource)

    def admin_login_update_session(
        self,
        resource: AdminLoginResource,
        session: Session,
    ) -> None:
        _, data = resource.content
        session.headers["Cookie"] = data["cookie_header"]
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
