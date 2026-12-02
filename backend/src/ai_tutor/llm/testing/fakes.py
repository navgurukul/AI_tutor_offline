import asyncio
import re
from collections.abc import AsyncGenerator

from ai_tutor.common.errors import ContentRefused, ModelTimeout, ModelUnavailable
from ai_tutor.common.types import ComponentHealth
from ai_tutor.llm.ports import (
    ChatCapabilities,
    ChatEvent,
    ChatRequest,
    Completed,
    TextDelta,
    UsageReport,
)

UNAVAILABLE = ("The tutor's AI model isn't running.", "This is the test model, switched off.")
STOPPED = ("The tutor's AI model stopped responding.", "Please ask again.")
REFUSED = ("The test model refused to answer that.", None)


class FakeChatModel:
    """Streams a scripted reply word by word, with no engine.

    It records every request, and counts streams that were opened and closed, so tests can
    check what the model was asked and that a stopped answer really closed its stream.
    """

    id = "fake:scripted"

    def __init__(
        self,
        reply: str,
        delay_s: float = 0.0,
        available: bool = True,
        fail_after_words: int | None = None,
        answers_online: bool = False,
        refuse_after_words: int | None = None,
    ) -> None:
        self.capabilities = ChatCapabilities(
            streaming=True,
            prefix_cache_reuse=False,
            max_context_tokens=4096,
            reports_prefill_timing=False,
        )
        self.reply = reply
        self.delay_s = delay_s
        self.available = available
        self.fail_after_words = (
            fail_after_words  # then raise ModelTimeout, as a stalled engine would
        )
        # then raise ContentRefused, as DeepSeek's content filter does
        self.refuse_after_words = refuse_after_words
        self.requests: list[ChatRequest] = []
        self.streams_opened = 0
        self.streams_closed = 0
        self.online = False  # plays a model that does not run on the laptop
        # Its answers say they are the online model's, as a hybrid model's online answer does,
        # so the tutor treats them as the online tutor's (a practice question is kept).
        self.answers_online = answers_online
        self.primed: list[str] = []  # each system prefix it was primed with, in order

    async def warm(self) -> None:
        if not self.available:
            raise ModelUnavailable(*UNAVAILABLE)

    async def prime(self, system_prefix: str) -> bool:
        if not self.available:
            raise ModelUnavailable(*UNAVAILABLE)
        self.primed.append(system_prefix)
        return True

    async def online_ready(self) -> bool:
        return self.online and self.available

    async def health(self) -> ComponentHealth:
        if not self.available:
            return ComponentHealth("unavailable", *UNAVAILABLE)
        return ComponentHealth("ready")

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatEvent, None]:
        self.requests.append(request)
        if not self.available:
            raise ModelUnavailable(*UNAVAILABLE)
        self.streams_opened += 1
        try:
            words = re.findall(r"\s*\S+", self.reply)
            for count, word in enumerate(words):
                if count == self.fail_after_words:
                    raise ModelTimeout(*STOPPED)
                if count == self.refuse_after_words:
                    raise ContentRefused(*REFUSED)
                await asyncio.sleep(self.delay_s)
                yield TextDelta(word)
            prompt = sum(len(message.content.split()) for message in request.messages)
            usage = UsageReport(
                prompt, len(words), prefill_ms=None, generation_ms=None, load_ms=None
            )
            yield Completed(usage, "stop", online=self.answers_online)
        finally:
            self.streams_closed += 1

    async def aclose(self) -> None:
        pass
