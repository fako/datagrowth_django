from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .models import HumanLoopRun
from .schema import coerce_form_data, form_fields
from .services import completion_url, respond_to_run


@login_required
@require_http_methods(["GET", "POST"])
def run_detail(request: HttpRequest, run_id: str) -> HttpResponse:
    run = get_object_or_404(HumanLoopRun, pk=run_id, owner=request.user)
    submitted: dict = {}
    if request.method == "POST":
        if run.status != HumanLoopRun.Status.INPUT_REQUIRED:
            raise Http404
        submitted = coerce_form_data(run.current_schema, request.POST)
        run = respond_to_run(run=run, response=submitted)
        if run.status == HumanLoopRun.Status.COMPLETED:
            return redirect(completion_url(run))

    show_errors = request.method == "POST"
    return render(
        request,
        "dghumanloop/run_detail.html",
        {
            "run": run,
            "fields": form_fields(run.current_schema, submitted),
            "errors": run.errors if show_errors else {},
            "non_field_errors": run.errors.get("__all__", []) if show_errors else [],
        },
    )
