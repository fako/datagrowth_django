from typing import Any
import json

from pydantic import Field, SecretStr, ValidationError

from datagrowth.registry import Tag
from datagrowth.resources import Resource, SessionResource
from datagrowth.resources.base import Result
from datagrowth.resources.session.pydantic import ResourceStep, Session
from datagrowth.signatures import InputsValidator, Signature


class FakeLoginInputs(InputsValidator):
    username: str = Field(min_length=1)
    password: SecretStr


class FakeLoginResource(Resource[Signature]):
    NAMESPACE = Tag(category="namespace", value="fake_login")
    INPUTS_VALIDATOR = FakeLoginInputs

    def prepare_inputs(self, inputs: InputsValidator) -> Signature:
        return Signature(
            uri=f"fake-login:{inputs.get_argument('username')}",
            type=self.type.value,
            kwargs={"username": inputs.get_argument("username")},
        )

    def extract(self, *args: Any, **kwargs: Any):
        inputs = self.INPUTS_VALIDATOR.from_inputs(*args, **kwargs)
        if inputs.password.get_secret_value() != "correct-password":
            raise ValidationError.from_exception_data(
                self.INPUTS_VALIDATOR.__name__,
                [
                    {
                        "type": "value_error",
                        "loc": ("password",),
                        "input": "",
                        "ctx": {"error": ValueError("Invalid password.")},
                    }
                ],
            )
        self.signature = self.prepare_inputs(inputs)
        self.status = 200
        self.result = Result(
            content_type="application/json",
            body='{"token":"encrypted-session-token"}',
        )
        return self

    @property
    def success(self) -> bool:
        return self.status == 200

    @property
    def content(self) -> tuple[str | None, Any]:
        content_type, body = super().content
        return content_type, json.loads(body) if isinstance(body, str) else body


class FakePageInputs(InputsValidator):
    page: int = Field(ge=0)


class FakePageResource(Resource[Signature]):
    NAMESPACE = Tag(category="namespace", value="fake_page")
    INPUTS_VALIDATOR = FakePageInputs

    def prepare_inputs(self, inputs: InputsValidator) -> Signature:
        page = int(inputs.get_argument("page"))
        return Signature(
            uri=f"fake-page:{page}",
            type=self.type.value,
            kwargs={"page": page},
        )

    def extract(self, *args: Any, **kwargs: Any):
        if self.signature is None or args or kwargs:
            self.signature = self.prepare_extract(*args, **kwargs)
        page = int(self.signature.kwargs["page"])
        self.status = 200
        self.result = Result(
            content_type="application/json",
            body=f'{{"page":{page},"token":"{self.signature.kwargs.get("token", "")}"}}',
        )
        return self

    @property
    def success(self) -> bool:
        return self.status == 200

    @property
    def content(self) -> tuple[str | None, Any]:
        content_type, body = super().content
        return content_type, json.loads(body) if isinstance(body, str) else body

    def next(self):
        if self.signature is None or int(self.signature.kwargs["page"]) >= 1:
            return None
        resource = self.__class__()
        resource.signature = resource.prepare_extract(page=1)
        return resource


class FakeSessionResource(SessionResource[FakePageResource, Signature]):
    SESSION_STEPS = [ResourceStep(name="Fake login", resource=FakeLoginResource)]
    main: FakePageResource = Field(default_factory=FakePageResource)

    def fake_login_update_session(
        self,
        resource: FakeLoginResource,
        session: Session,
    ) -> None:
        _, data = resource.content
        session.parameters["token"] = data["token"]
        session.is_ready = True

    def prepare_main_signature(self, signature: Signature) -> Signature:
        kwargs = dict(signature.kwargs)
        kwargs.update(self.session.parameters)
        return signature.model_copy(update={"kwargs": kwargs})
