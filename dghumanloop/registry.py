from dataclasses import dataclass

from datagrowth.registry import Tag


@dataclass(frozen=True)
class SessionWorkflow:
    slug: str
    title: str
    resource_tag: Tag
    completion_url_name: str


class WorkflowRegistry:
    def __init__(self) -> None:
        self._workflows: dict[str, SessionWorkflow] = {}

    def register(self, workflow: SessionWorkflow) -> SessionWorkflow:
        existing = self._workflows.get(workflow.slug)
        if existing is not None and existing != workflow:
            raise ValueError(f"Conflicting human-loop workflow registration: {workflow.slug}")
        self._workflows[workflow.slug] = workflow
        return workflow

    def get(self, slug: str) -> SessionWorkflow:
        try:
            return self._workflows[slug]
        except KeyError as error:
            raise KeyError(f"Unknown human-loop workflow: {slug}") from error

    def all(self) -> tuple[SessionWorkflow, ...]:
        return tuple(self._workflows.values())

    def clear(self) -> None:
        self._workflows.clear()


registry = WorkflowRegistry()


def register_session_workflow(
    *,
    slug: str,
    title: str,
    resource_tag: str | Tag,
    completion_url_name: str,
) -> SessionWorkflow:
    if isinstance(resource_tag, str):
        resource_tag = Tag.from_string(resource_tag)
    return registry.register(
        SessionWorkflow(
            slug=slug,
            title=title,
            resource_tag=resource_tag,
            completion_url_name=completion_url_name,
        )
    )
