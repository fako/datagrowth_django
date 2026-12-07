from typing import ClassVar, Self

from pydantic import Field

from datagrowth.registry import Tag
from datagrowth.resources.http.pydantic import HttpResource
from datagrowth.signatures import InputsValidator
import datagrowth.django.resources.extractors  # noqa: F401 registers the django_client extractor


class ChaosdataInputs(InputsValidator):
    # Only inputs that get passed explicitly end up in the signature,
    # so page and page_size have no defaults: the URL needs them.
    dataset: str = Field(pattern=r"^[-a-zA-Z0-9_]+$")
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)


class ChaosdataResource(HttpResource):
    """
    Reads a page of documents from /chaosdata/<dataset>/ inside this Django process.
    Call next() to get the Resource for the next page, which still needs extract().

        resource = ChaosdataResource().extract(dataset="zi-functies", page=1, page_size=25)
    """

    EXTRACTOR: ClassVar[Tag | None] = Tag(category="extractor", value="django_client")
    INPUTS_VALIDATOR = ChaosdataInputs
    URI_TEMPLATE: ClassVar[str] = "/chaosdata/{dataset}/"
    # The test client sends "testserver" as host by default, which ALLOWED_HOSTS only allows during tests
    HEADERS: ClassVar[dict[str, str]] = {"Host": "127.0.0.1"}

    def parameters(self) -> dict[str, str]:
        return {"page": "{page}", "page_size": "{page_size}"}

    def next(self) -> Self | None:
        if not self.success or self.signature is None:
            return None
        _, data = self.content
        next_page = data.get("next_page") if isinstance(data, dict) else None
        if next_page is None:
            return None
        resource = self.__class__(config=self.config)
        resource.signature = resource.prepare_extract(
            dataset=self.signature.kwargs["dataset"],
            page=next_page,
            page_size=self.signature.kwargs["page_size"],
        )
        return resource
