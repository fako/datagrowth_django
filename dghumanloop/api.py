from typing import Any
from uuid import UUID

from django.shortcuts import get_object_or_404
from ninja import Field, NinjaAPI, Schema
from ninja.security import django_auth

from .models import HumanLoopRun
from .services import create_run, respond_to_run


api = NinjaAPI(auth=django_auth, urls_namespace="human-loop-api")


class CreateRunRequest(Schema):
    workflow_slug: str
    inputs: dict[str, Any] = Field(default_factory=dict)


class RunResponseRequest(Schema):
    response: dict[str, Any]


def serialize_run(run: HumanLoopRun) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(run.pk),
        "workflow_slug": run.workflow_slug,
        "status": run.status,
        "schema": run.current_schema,
        "errors": run.errors,
        "failure_message": run.failure_message,
    }
    if run.status == HumanLoopRun.Status.COMPLETED:
        data["result"] = run.get_payload().get("pages", [])
    return data


@api.post("/runs")
def create_run_endpoint(request, payload: CreateRunRequest):
    run = create_run(
        workflow_slug=payload.workflow_slug,
        owner=request.user,
        inputs=payload.inputs,
    )
    return serialize_run(run)


@api.get("/runs/{run_id}")
def get_run_endpoint(request, run_id: UUID):
    run = get_object_or_404(HumanLoopRun, pk=run_id, owner=request.user)
    return serialize_run(run)


@api.post("/runs/{run_id}/responses")
def respond_run_endpoint(request, run_id: UUID, payload: RunResponseRequest):
    run = get_object_or_404(HumanLoopRun, pk=run_id, owner=request.user)
    return serialize_run(respond_to_run(run=run, response=payload.response))
