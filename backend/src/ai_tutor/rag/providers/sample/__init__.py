"""Six hardcoded passages from NCERT Science, Class 9, standing in for retrieval until the real
knowledge base lands (05). Read-only and in memory."""

from ai_tutor.rag.providers.sample.knowledge_base import (
    SampleKnowledgeBase,
    SampleSettings,
    create_knowledge_base,
)

__all__ = ["SampleKnowledgeBase", "SampleSettings", "create_knowledge_base"]
