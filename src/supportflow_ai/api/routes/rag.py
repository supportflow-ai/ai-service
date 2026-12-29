from __future__ import annotations

import logging
import math
from time import perf_counter
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, field_validator
from starlette.concurrency import run_in_threadpool

from supportflow_ai.api.dependencies import authorize_service
from supportflow_ai.domain.errors import InvalidProviderOutputError
from supportflow_ai.domain.knowledge import PROFILE

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["rag"])

MIN_EVIDENCE_SCORE = 0.35


class EmbeddingQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=False)

    request_id: UUID = Field(alias="requestId")
    text: str = Field(min_length=1, max_length=16_384)
    profile_id: str = Field(alias="profileId", min_length=1, max_length=100)


class EmbeddingQueryResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    request_id: UUID = Field(alias="requestId")
    profile_id: str = Field(alias="profileId")
    model: str
    dimensions: int
    vector: list[float]


class RetrievedChunk(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=False)

    article_id: UUID = Field(alias="articleId")
    title: str = Field(min_length=1, max_length=300)
    section: str | None = Field(default=None, max_length=300)
    snippet: str = Field(min_length=1, max_length=4000)
    score: StrictFloat | StrictInt = Field(ge=0.0, le=1.0)
    version: StrictInt | None = Field(default=None, ge=1)
    published_at: str | None = Field(default=None, alias="publishedAt", max_length=64)

    @field_validator("title", "snippet")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class RagSynthesizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=False)

    request_id: UUID = Field(alias="requestId")
    ticket_title: str = Field(alias="ticketTitle", min_length=1, max_length=300)
    ticket_description: str = Field(alias="ticketDescription", min_length=1, max_length=16_384)
    retrieved_chunks: list[RetrievedChunk] = Field(
        alias="retrievedChunks",
        default_factory=list,
        max_length=10,
    )


class RagCitationResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    article_id: UUID = Field(alias="articleId")
    title: str
    section: str | None = None
    snippet: str
    score: float | None = None
    version: int | None = None
    published_at: str | None = Field(default=None, alias="publishedAt")


class RagSynthesizeResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    request_id: UUID = Field(alias="requestId")
    outcome: str
    answer: str | None = None
    citations: list[RagCitationResponse] = Field(default_factory=list)
    model: str | None = None
    confidence: str | None = None
    score: float | None = None


def _band_for_score(score: float) -> str:
    if score >= 0.75:
        return "High"
    if score >= 0.40:
        return "Medium"
    return "Low"


@router.post(
    "/embeddings:query",
    response_model=EmbeddingQueryResponse,
    response_model_by_alias=True,
    dependencies=[Depends(authorize_service)],
)
async def embed_query(payload: EmbeddingQueryRequest, request: Request) -> EmbeddingQueryResponse:
    started = perf_counter()
    preparer = request.app.state.prepare_knowledge_index
    if preparer is None:
        raise HTTPException(503, detail={"code": "embedding_provider_unavailable"})
    if payload.profile_id != PROFILE.id:
        raise HTTPException(400, detail={"code": "unsupported_embedding_profile"})
    embedder = preparer.embedder
    if not getattr(embedder, "ready", True):
        raise HTTPException(503, detail={"code": "embedding_provider_unavailable"})
    query_text = payload.text.strip()
    if not query_text:
        raise HTTPException(400, detail={"code": "blank_query"})

    capacity = getattr(preparer, "_capacity", None)
    if capacity is not None and not capacity.acquire(blocking=False):
        raise HTTPException(503, detail={"code": "embedding_busy"})
    try:
        vectors = await run_in_threadpool(embedder.embed_many, [f"query: {query_text}"])
    except ValueError as exc:
        raise HTTPException(400, detail={"code": "query_too_long"}) from exc
    finally:
        if capacity is not None:
            capacity.release()
    if not vectors or not vectors[0]:
        raise InvalidProviderOutputError("empty_embedding_vector")
    vector = [float(value) for value in vectors[0]]
    if any(not math.isfinite(value) for value in vector):
        raise InvalidProviderOutputError("non_finite_embedding_vector")
    logger.info(
        "embedding_query_completed",
        extra={
            "request_id": str(payload.request_id),
            "provider": getattr(embedder, "model_name", PROFILE.model),
            "duration_ms": round((perf_counter() - started) * 1000, 2),
            "outcome": "success",
        },
    )
    return EmbeddingQueryResponse(
        requestId=payload.request_id,
        profileId=payload.profile_id,
        model=getattr(embedder, "model_name", PROFILE.model),
        dimensions=len(vector),
        vector=vector,
    )


@router.post(
    "/rag:synthesize",
    response_model=RagSynthesizeResponse,
    response_model_by_alias=True,
    dependencies=[Depends(authorize_service)],
)
async def synthesize_rag(payload: RagSynthesizeRequest) -> RagSynthesizeResponse:
    started = perf_counter()
    qualified = sorted(
        (chunk for chunk in payload.retrieved_chunks if chunk.score >= MIN_EVIDENCE_SCORE),
        key=lambda item: item.score,
        reverse=True,
    )[:3]

    if not qualified:
        logger.info(
            "rag_synthesize_completed",
            extra={
                "request_id": str(payload.request_id),
                "provider": "extractive-v1",
                "duration_ms": round((perf_counter() - started) * 1000, 2),
                "outcome": "no_evidence",
            },
        )
        return RagSynthesizeResponse(
            requestId=payload.request_id,
            outcome="NoEvidence",
            answer=None,
            citations=[],
            model="extractive-v1",
            confidence=None,
            score=None,
        )

    top_score = float(qualified[0].score)
    summary_lines = [
        (
            f"- {chunk.title}"
            + (f" ({chunk.section})" if chunk.section else "")
            + f": {chunk.snippet.strip()}"
        )
        for chunk in qualified
    ]
    answer = "Các hướng dẫn liên quan từ Kho tri thức:\n" + "\n".join(summary_lines)
    logger.info(
        "rag_synthesize_completed",
        extra={
            "request_id": str(payload.request_id),
            "provider": "extractive-v1",
            "duration_ms": round((perf_counter() - started) * 1000, 2),
            "outcome": "answered",
        },
    )

    return RagSynthesizeResponse(
        requestId=payload.request_id,
        outcome="Answered",
        answer=answer,
        citations=[
            RagCitationResponse(
                articleId=chunk.article_id,
                title=chunk.title,
                section=chunk.section,
                snippet=chunk.snippet,
                score=round(float(chunk.score), 4),
                version=chunk.version,
                publishedAt=chunk.published_at,
            )
            for chunk in qualified
        ],
        model="extractive-v1",
        confidence=_band_for_score(top_score),
        score=round(top_score, 4),
    )
