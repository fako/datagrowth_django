from typing import Any

from django.conf import settings
from django.core.paginator import EmptyPage, Paginator
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from ninja import NinjaAPI, Query
from ninja.errors import HttpError

from .models import ChaosDataset, ChaosDocument


api = NinjaAPI(urls_namespace="chaosdata", title="Chaosdata")


@api.get("/{slug}/", url_name="dataset")
def list_documents(
    request: HttpRequest,
    slug: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(settings.CHAOSDATA_PAGE_SIZE, ge=1, le=settings.CHAOSDATA_MAX_PAGE_SIZE),
) -> dict[str, Any]:
    dataset = get_object_or_404(ChaosDataset, slug=slug)
    paginator = Paginator(dataset.documents.order_by("pk"), page_size)
    try:
        documents = paginator.page(page)
    except EmptyPage:
        raise HttpError(404, f"Page {page} does not exist, dataset '{slug}' has {paginator.num_pages} pages.")
    return {
        "dataset": dataset.slug,
        "count": paginator.count,
        "page": documents.number,
        "page_size": page_size,
        "num_pages": paginator.num_pages,
        "next_page": documents.next_page_number() if documents.has_next() else None,
        "previous_page": documents.previous_page_number() if documents.has_previous() else None,
        "results": [
            {
                "id": document.identifier,
                "url": f"/chaosdata/{dataset.slug}/{document.identifier}/",
                "data": document.data,
            }
            for document in documents
        ],
    }


@api.get("/{slug}/{document_id}/", url_name="document")
def get_document(request: HttpRequest, slug: str, document_id: str) -> dict[str, Any]:
    document = get_object_or_404(ChaosDocument, dataset__slug=slug, identifier=document_id)
    return {
        "id": document.identifier,
        "dataset": slug,
        "data": document.data,
    }
