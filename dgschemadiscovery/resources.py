from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from datagrowth.registry import Tag
from datagrowth.vendors.anthropic.resources import AnthropicPromptResource


HAIKU = Tag(category="llm", value="anthropic/claude-haiku-5-5")


class SchemaProposal(BaseModel):
    """
    The answer of the LLM to the update_schema and reconcile_schema prompts.
    Structured output needs closed object schemas, so a schema can't be an open object field here.
    The schema comes back as a JSON string instead, which SchemaDiscovery parses itself.
    """

    model_config = ConfigDict(extra="forbid")

    json_schema: str = Field(description="The complete new JSON Schema (draft 2020-12), serialised as a JSON string")
    explanation: str = Field(description="A short explanation of what changed compared to the earlier schema")


class SchemaDiscoveryPromptResource(AnthropicPromptResource):
    """
    Sends the schema discovery prompts to Haiku 5.5.

    The Resource uses DjangoStorage, but this app doesn't decide where responses get stored.
    A project that runs discovery lists "schemadiscoverypromptresource" in the DGRESOURCES of one of its own
    ResourceStorageModels. Without such a model, loading or saving a response raises ImproperlyConfigured.
    """

    DEFAULT_MODEL: ClassVar[Tag | None] = HAIKU
    STORAGE: ClassVar[Tag | None] = Tag(category="storage", value="django")

    # DjangoStorage loads Resources without their llm, so the field needs a default for stored responses to load.
    llm: Tag = Field(default=HAIKU)
