"""API endpoints for querying crawled website content."""

from fastapi import APIRouter, HTTPException, Request

from e2e.model.request_response import QueryRequest, QueryResponse
from e2e.service.web_query_service import WebQueryService
from e2e.util.logging_utils import ensure_request_id, get_logger, set_request_id

router = APIRouter()
service = WebQueryService()
logger = get_logger("web_crawl_service.api.query")


@router.post(
    "/query",
    response_model=QueryResponse,
    summary="Query crawled content with RAG",
    description="Embeds the supplied query, performs similarity search against stored chunks, and returns an LLM-generated answer with source references.",
    tags=["Web Crawl"]
)
def query_website(request: Request, payload: QueryRequest) -> QueryResponse:
    incoming_request_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id")
    request_id = incoming_request_id or ensure_request_id()
    set_request_id(request_id)
    logger.info("Received query request", extra={"top_k": payload.top_k, "query_length": len(payload.query)})
    try:
        response = service.query(payload)
        logger.info("Query request completed", extra={"sources": len(response.sources)})
        return QueryResponse(
            answer=response.answer,
            sources=response.sources,
            request_id=request_id,
        )
    except Exception as exc:  # pragma: no cover - defensive path
        logger.exception("Query request failed", extra={"top_k": payload.top_k})
        raise HTTPException(status_code=500, detail=str(exc)) from exc
