from typing import Any

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from pydantic import ValidationError

from datagrowth.exceptions import DGResourceException, DGSessionInputRequired
from datagrowth.registry import DATAGROWTH_REGISTRY
from datagrowth.resources import SessionResource

from .models import HumanLoopRun
from .registry import registry
from .schema import public_json_schema, validation_errors


TOKEN_SALT = "dghumanloop.completion"


def create_run(*, workflow_slug: str, owner: Any, inputs: dict[str, Any] | None = None) -> HumanLoopRun:
    workflow = registry.get(workflow_slug)
    resource = DATAGROWTH_REGISTRY.get_resource(workflow.resource_tag)
    if not isinstance(resource, SessionResource):
        raise TypeError(f"Registered resource for {workflow_slug} is not a SessionResource.")

    resource = resource.extract(**(inputs or {}))
    run = HumanLoopRun(workflow_slug=workflow.slug, owner=owner)
    run.set_payload({"resource": _dump_resource(resource), "pages": []})
    run.save()
    return advance_run(run=run, response={}, is_new=True)


def respond_to_run(*, run: HumanLoopRun, response: dict[str, Any]) -> HumanLoopRun:
    with transaction.atomic():
        locked = HumanLoopRun.objects.select_for_update().get(pk=run.pk)
        if locked.status not in {
            HumanLoopRun.Status.RUNNING,
            HumanLoopRun.Status.INPUT_REQUIRED,
        }:
            return locked
        return _advance_locked(locked, response, is_new=False)


def advance_run(
    *,
    run: HumanLoopRun,
    response: dict[str, Any],
    is_new: bool = True,
) -> HumanLoopRun:
    with transaction.atomic():
        locked = HumanLoopRun.objects.select_for_update().get(pk=run.pk)
        return _advance_locked(locked, response, is_new=is_new)


def _advance_locked(
    run: HumanLoopRun,
    response: dict[str, Any],
    *,
    is_new: bool,
) -> HumanLoopRun:
    workflow = registry.get(run.workflow_slug)
    resource_class = DATAGROWTH_REGISTRY.get_class(workflow.resource_tag)
    payload = run.get_payload()
    resource = resource_class.model_validate(payload["resource"])
    run.status = HumanLoopRun.Status.RUNNING
    run.errors = {}
    run.failure_message = ""

    try:
        if isinstance(resource, SessionResource):
            response = {**response, **resource.session.parameters}
        resource = resource.extract(**response)
        pages = list(payload.get("pages", []))
        while True:
            _, content = resource.content
            _require_json_value(content)
            pages.append(content)
            if len(pages) > settings.HUMANLOOP_MAX_PAGES:
                raise RuntimeError("Human-loop result exceeded HUMANLOOP_MAX_PAGES.")
            next_resource = resource.next()
            if next_resource is None:
                break
            resource = next_resource.extract()
        run.status = HumanLoopRun.Status.COMPLETED
        run.current_schema = {}
        run.completed_at = timezone.now()
        run.set_payload({"resource": _dump_resource(resource), "pages": pages})
    except DGSessionInputRequired as error:
        validator = error.resource.INPUTS_VALIDATOR
        run.status = HumanLoopRun.Status.INPUT_REQUIRED
        run.current_schema = public_json_schema(validator)
        if not is_new and isinstance(error.__cause__, ValidationError):
            run.errors = validation_errors(error.__cause__)
        run.set_payload(
            {
                "resource": _dump_resource(resource),
                "pages": payload.get("pages", []),
            }
        )
    except (DGResourceException, RuntimeError, TypeError, ValueError) as error:
        run.status = HumanLoopRun.Status.FAILED
        run.failure_message = str(error)
        failed_resource = getattr(error, "resource", resource)
        if isinstance(failed_resource, SessionResource):
            resource = failed_resource
        run.set_payload({"resource": _dump_resource(resource), "pages": payload.get("pages", [])})

    run.save()
    return run

def completion_url(run: HumanLoopRun) -> str:
    workflow = registry.get(run.workflow_slug)
    token = signing.dumps(
        {"run_id": str(run.pk), "owner_id": run.owner_id},
        salt=TOKEN_SALT,
        compress=True,
    )
    return f"{reverse(workflow.completion_url_name)}?token={token}"


def claim_result(*, token: str, owner: Any) -> tuple[HumanLoopRun, list[Any]]:
    data = signing.loads(
        token,
        salt=TOKEN_SALT,
        max_age=settings.HUMANLOOP_TOKEN_MAX_AGE,
    )
    if data["owner_id"] != owner.pk:
        raise PermissionError("This completion token belongs to another user.")

    with transaction.atomic():
        run = HumanLoopRun.objects.select_for_update().get(
            pk=data["run_id"],
            owner=owner,
        )
        if run.status == HumanLoopRun.Status.CONSUMED:
            return run, []
        if run.status != HumanLoopRun.Status.COMPLETED:
            raise ValueError("Human-loop run is not completed.")
        pages = run.get_payload().get("pages", [])
        run.status = HumanLoopRun.Status.CONSUMED
        run.consumed_at = timezone.now()
        run.clear_payload()
        run.save()
        return run, pages


def _dump_resource(resource: SessionResource) -> dict[str, Any]:
    return resource.model_dump(mode="json", context={"config_protected": True})


def _require_json_value(value: Any) -> None:
    import json

    try:
        json.dumps(value)
    except (TypeError, ValueError) as error:
        raise TypeError("Human-loop resource results must be JSON serializable.") from error
