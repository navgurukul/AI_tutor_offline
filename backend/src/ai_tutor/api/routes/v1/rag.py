"""Retrieval API, independent of the conversation/LLM response contract."""

import asyncio
import logging
import time

from fastapi import APIRouter

from ai_tutor.api.dependencies import RagDependency
from ai_tutor.api.schemas.common import Problem
from ai_tutor.api.schemas.rag import RetrievedChunk, RetrieveRequest, RetrieveResponse
from ai_tutor.common.logs import log_event

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/rag", tags=["rag"],
    responses={
        status: {"content": {"application/problem+json": {"schema": Problem.model_json_schema()}}}
        for status in (422, 503)
    },
)


@router.post("/retrieve", operation_id="retrievePassages")
async def retrieve_passages(body: RetrieveRequest, rag: RagDependency) -> RetrieveResponse:
    started = time.perf_counter()
    k = body.k if body.k is not None else rag.retrieval.k
    max_distance = (
        body.max_distance if body.max_distance is not None else rag.retrieval.max_distance
    )
    chunks = await asyncio.to_thread(
        rag.knowledge_base.retrieve, body.query, body.grade, body.subject, k, max_distance,
    )
    log_event(
        logger,
        "rag.retrieved",
        retrieval_ms=round((time.perf_counter() - started) * 1000),
        passages=len(chunks),
    )
    return RetrieveResponse(chunks=[RetrievedChunk.model_validate(chunk) for chunk in chunks])
