"""Calls the selected online chat model and returns its JSON response as text."""

import json
import logging

from ai_tutor.common.logs import private_model_input
from ai_tutor.common.logs import log_event
from ai_tutor.llm import ChatModel
from ai_tutor.tutor.practice import _ask_json
from ai_tutor.tutor.memory.prompt import build_extractor_prompt

MAX_TOKENS = 700

logger = logging.getLogger(__name__)


class MemoryExtractionError(Exception):
    """The model did not return a JSON object for memory extraction."""


class MemoryExtractor:
    async def extract(
        self,
        model: ChatModel,
        student_message: str,
        last_assistant_message: str = "",
        existing_keys: tuple[str, ...] = (),
        unclassified: tuple[tuple[str, str], ...] = (),
        domain_catalog: tuple[tuple[str, str], ...] = (),
    ) -> str:
        system, user = build_extractor_prompt(
            student_message, last_assistant_message, existing_keys, unclassified,
            domain_catalog,
        )
        token = private_model_input.set(True)
        log_event(
            logger, "memory.extractor_prompt_built",
            system_chars=len(system),
            user_chars=len(user),
        )
        try:
            data = await _ask_json(model, system, user, MAX_TOKENS)
            log_event(
                logger, "memory.extractor_responded",
                system_chars=len(system),
                user_chars=len(user),
            )
        finally:
            private_model_input.reset(token)
        if data is None:
            raise MemoryExtractionError("extractor returned no JSON object")
        return json.dumps(data, ensure_ascii=False)
