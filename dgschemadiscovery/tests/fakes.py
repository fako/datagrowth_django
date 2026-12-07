import json
from typing import Any, ClassVar

from datagrowth.resources.base import Result
from datagrowth.resources.prompt.pydantic import PromptErrorCodes

from dgschemadiscovery.resources import SchemaProposal


class FakeSchemaPromptResource:
    """
    Answers schema discovery prompts with scripted answers and records the prompts it gets.

    Script answers with FakeSchemaPromptResource.script(...) before discovery:
     * a dict is a schema that the fake answers with
     * a str is the raw json_schema text of the answer, for answers that aren't valid JSON
     * None is an unsuccessful answer, like when the LLM runs out of tokens
    """

    answers: ClassVar[list[Any]] = []
    prompts: ClassVar[list[dict[str, Any]]] = []

    @classmethod
    def script(cls, *answers: Any) -> None:
        cls.answers = list(answers)
        cls.prompts = []

    def __init__(self) -> None:
        self.status = 0
        self.result: Result | None = None
        self.proposal: SchemaProposal | None = None

    def extract(self, template: str, output: type, context: dict[str, Any], options: dict[str, Any]) -> "FakeSchemaPromptResource":
        self.prompts.append({"template": template, "context": context, "options": options})
        if not self.answers:
            raise AssertionError(f"FakeSchemaPromptResource got an unscripted prompt for {template}")
        answer = self.answers.pop(0)
        if answer is None:
            self.status = PromptErrorCodes.MAX_TOKENS_EXCEEDED.value
            self.result = Result(content_type="unknown/unknown", head={}, body="", errors="Fake ran out of tokens.")
            return self
        json_schema = answer if isinstance(answer, str) else json.dumps(answer)
        self.status = 200
        self.result = Result(content_type="application/json", head={}, body="")
        self.proposal = SchemaProposal(json_schema=json_schema, explanation=f"Fake answer {len(self.prompts)}")
        return self

    def close(self) -> "FakeSchemaPromptResource":
        return self

    @property
    def success(self) -> bool:
        return self.status == 200

    @property
    def content(self) -> tuple[str | None, Any]:
        return "application/json", self.proposal

    def get_token_usage(self) -> dict[str, int]:
        return {"prompt": 100, "completion": 10, "total": 110}


class FakeDocumentsResource:
    """
    A source of documents for discovery. Every page is a list of documents under "documents",
    and next() returns the Resource for the next page until the pages run out.
    """

    def __init__(self, pages: list[list[Any]], index: int = 0) -> None:
        self.pages = pages
        self.index = index
        self.result: Result | None = None

    def extract(self) -> "FakeDocumentsResource":
        self.result = Result(content_type="application/json", head={}, body="")
        return self

    @property
    def content(self) -> tuple[str | None, Any]:
        return "application/json", {"documents": self.pages[self.index]}

    def next(self) -> "FakeDocumentsResource | None":
        if self.index + 1 >= len(self.pages):
            return None
        return FakeDocumentsResource(self.pages, self.index + 1)
