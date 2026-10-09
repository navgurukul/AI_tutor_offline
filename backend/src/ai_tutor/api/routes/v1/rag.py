"""Retrieval API, independent of the conversation/LLM response contract."""

import asyncio

from fastapi import APIRouter

from ai_tutor.api.dependencies import RagDependency
from ai_tutor.api.schemas.common import Problem
from ai_tutor.api.schemas.rag import RetrievedChunk, RetrieveRequest, RetrieveResponse

router = APIRouter(
    prefix="/rag", tags=["rag"],
    responses={
        status: {"content": {"application/problem+json": {"schema": Problem.model_json_schema()}}}
        for status in (422, 503)
    },
)


@router.post("/retrieve", operation_id="retrievePassages")
async def retrieve_passages(body: RetrieveRequest, rag: RagDependency) -> RetrieveResponse:
    chunks = await asyncio.to_thread(
        rag.knowledge_base.retrieve, body.query, body.grade, body.subject, body.k, body.max_distance,
    )
    return RetrieveResponse(chunks=[RetrievedChunk.model_validate(chunk) for chunk in chunks])
