from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from dghumanloop.models import HumanLoopRun
from dghumanloop.services import claim_result, completion_url, create_run

from .models import AdminUserStatsModel
from .services import aggregate_admin_user_pages


@login_required
@require_GET
def index(request: HttpRequest) -> HttpResponse:
    stats = AdminUserStatsModel.objects.filter(run__owner=request.user).first()
    return render(request, "workflows/index.html", {"stats": stats})


@login_required
@require_POST
def start_admin_user_stats(request: HttpRequest) -> HttpResponse:
    run = create_run(
        workflow_slug="admin-user-stats",
        owner=request.user,
        inputs={"page": 1},
    )
    if run.status == HumanLoopRun.Status.COMPLETED:
        return redirect(completion_url(run))
    return redirect("dghumanloop:run-detail", run_id=run.pk)


@login_required
@require_GET
def complete_admin_user_stats(request: HttpRequest) -> HttpResponse:
    token = request.GET.get("token", "")
    with transaction.atomic():
        run, pages = claim_result(token=token, owner=request.user)
        stats = AdminUserStatsModel.objects.filter(run=run).first()
        if stats is None:
            values = aggregate_admin_user_pages(pages)
            stats = AdminUserStatsModel.objects.create(run=run, **values)
    return redirect("workflows:admin-user-stats-result", stats_id=stats.pk)


@login_required
@require_GET
def admin_user_stats_result(request: HttpRequest, stats_id: int) -> HttpResponse:
    stats = get_object_or_404(AdminUserStatsModel, pk=stats_id, run__owner=request.user)
    return render(request, "workflows/result.html", {"stats": stats})
