"""Application-scoped services shared by versioned API routes."""

from typing import Annotated

from fastapi import Depends, Request

from ai_tutor.common.errors import TutorError
from ai_tutor.composition.rag import RagComponents
from ai_tutor.rag.config import RagSettings


def get_rag(request: Request) -> RagComponents:
    components = getattr(request.app.state, "rag", None)
    if not isinstance(components, RagComponents):
        raise TutorError("RAG_UNAVAILABLE", "RAG services are not initialized; run the app lifespan.")
    return components


def get_rag_settings(request: Request) -> RagSettings:
    return request.app.state.rag_settings


RagDependency = Annotated[RagComponents, Depends(get_rag)]
RagSettingsDependency = Annotated[RagSettings, Depends(get_rag_settings)]
