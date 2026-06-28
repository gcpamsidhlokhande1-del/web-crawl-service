"""Service for querying crawled content using embeddings and Gemini."""

import os

from vertexai.generative_models import GenerativeModel

from e2e.bigquery.big_query import BigQueryClient
from e2e.model.request_response import QueryRequest, QueryResponse
from e2e.util.logging_utils import get_logger


logger = get_logger("web_crawl_service.query")


class WebQueryService:
    def __init__(self) -> None:
        self.bq = BigQueryClient()
        self.llm_model = None
        try:
            self.llm_model = GenerativeModel(os.getenv("LLM_MODEL", "gemini-2.5-pro"))
        except Exception:
            self.llm_model = None

    def query(self, payload: QueryRequest) -> QueryResponse:
        logger.info("Executing query", extra={"top_k": payload.top_k, "query_length": len(payload.query)})
        query_embedding = self.bq.embed_text(payload.query)
        logger.debug("Generated query embedding", extra={"embedding_size": len(query_embedding)})
        matches = self.bq.vector_search(query_embedding, payload.top_k)

        if not matches:
            logger.info("Query returned no matches")
            return QueryResponse(answer="No relevant content was found.", sources=[])

        context = "\n\n".join(row.get("content_text", "") for row in matches if row.get("content_text"))
        prompt = f"""
You are an AI assistant answering questions based on the provided context.
Context:
{context}

Question: {payload.query}
Answer:
"""

        if self.llm_model is None:
            answer = "Gemini model is not available in this environment."
            logger.warning("LLM model unavailable for query response")
        else:
            logger.debug("Generating LLM response", extra={"match_count": len(matches)})
            response = self.llm_model.generate_content(prompt)
            answer = getattr(response, "text", str(response))

        logger.info("Query response generated", extra={"source_count": len(matches)})

        return QueryResponse(
            answer=answer,
            sources=[
                {
                    "url": row.get("website_url", ""),
                    "section_name": row.get("section_name", ""),
                    "content_snippet": row.get("content_text", "")[:200],
                }
                for row in matches
            ],
        )
