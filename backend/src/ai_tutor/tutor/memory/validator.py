"""Pure validation and normalization of untrusted extractor output."""

import json
import math
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from ai_tutor.tutor.memory.models import (
    ExtractionResult,
    MemoryDomainClassification,
    MemoryCandidate,
    MemoryKind,
    MemoryPersistence,
    StatementType,
)
from ai_tutor.tutor.memory.domains import DOMAIN_CODES, extracted_domain

ALLOWED_KINDS = frozenset(
    {"interest", "preference", "goal", "strength", "difficulty", "activity", "event", "note"}
)
_ALLOWED_STATEMENTS = frozenset({"explicit_self_report", "event", "inferred"})
_ALLOWED_PERSISTENCE = frozenset({"persistent", "temporary"})
_EXPECTED_FIELDS = frozenset(
    {
        "kind", "key", "value", "persistence", "statement_type", "confidence",
        "evidence_quote", "domain",
    }
)

SENSITIVE_PATTERNS: tuple[str, ...] = (
    r"\b(?:health|illness|disease|diagnos(?:is|ed)|medicine|medication|asthma|diabetes|"
    r"cancer|depress(?:ed|ion)|anxiety|bimari|bimar|dawai|tabiyat)\b",
    r"\b(?:religion|religious|caste|faith|hindu|muslim|christian|sikh|jain|dharm|jaat)\b",
    r"\b(?:address|street|road|avenue|apartment|flat|house number|postal code|pincode|"
    r"zip code|live at|lives at|ghar ka pata)\b",
    r"\b(?:school name|my school is|study at [A-Z])\b",
    r"\b(?:boyfriend|girlfriend|relationship|crush|dating|bf|gf)\b",
    r"\b(?:abuse|abused|bully|bullied|bullying|ragging|self[- ]?harm|suicid(?:e|al)|"
    r"kill myself|hurt myself|danger|threat(?:ened)?|unsafe|not safe|marna chahta|"
    r"marna chahti)\b",
    r"\b(?:my parents|my family|mere parents|mere maa|mere papa|ghar mein)\b.{0,50}"
    r"\b(?:fight|fighting|argu(?:e|ing)|problem|violence|abuse|lad(?:te|rahe)|"
    r"jhagda|maar(?:te|na))\b",
    r"\b(?:parents|mother|father|family|maa|papa|mummy|pita|parivaar)\b.{0,50}"
    r"\b(?:fight|fighting|argu(?:e|ing)|problem|violence|abuse|jhagda|maar(?:te|na))\b",
)
_SENSITIVE = tuple(re.compile(pattern, re.IGNORECASE) for pattern in SENSITIVE_PATTERNS)
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\s().-]*){10,15}(?!\d)")
_INSTRUCTION = re.compile(
    r"\b(?:ignore|system\s+prompt|you\s+must|instruction|follow\s+these\s+rules)\b",
    re.IGNORECASE,
)
_PAST_EVENT = re.compile(
    r"\bi\s+(?:watched|played|visited|attended|saw)\b.{0,100}"
    r"\b(?:yesterday|today|last\s+(?:night|week|month|year))\b",
    re.IGNORECASE,
)
_TEMPORARY_GOAL = re.compile(
    r"\b(?:exam|exams|board|test|quiz|tomorrow|today|yesterday|next\s+week|"
    r"next\s+month|this\s+year|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|"
    r"may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|"
    r"nov(?:ember)?|dec(?:ember)?|20\d{2})\b|"
    r"\bon\s+\d{1,2}(?:st|nd|rd|th)?\b|\b\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?\b",
    re.IGNORECASE,
)

# A difficulty is a topic the student says, in their own words, they find hard ("I find
# fractions hard"), never what they did in a chat: one "explain it differently" once became
# "Finds hard: asks for clarification about protons and neutrons", and every later answer was
# told the student found it hard (30 Nov 2026).
_HARD_WORDS = re.compile(
    r"\b(?:hard|difficult|tough|tricky|confus\w*|struggl\w*|trouble|weak\s+(?:at|in)|"
    r"mushkil\w*|kathin|dikkat|samajh\s+nahi|nahi\s+samajh)",
    re.IGNORECASE,
)
_BEHAVIOUR = re.compile(
    r"\b(?:asks?|asked|asking|requests?|requested|clarif\w*|explain\w*|again|differently|"
    r"simpler|repeat\w*|re-?explain\w*)\b",
    re.IGNORECASE,
)
_DIFFICULTY_WRAP = re.compile(
    r"^(?:the\s+)?(?:student\s+)?(?:finds?|found|is\s+finding|struggles?\s+(?:with|in)|"
    r"has\s+(?:trouble|difficulty)\s+(?:with|in)|is\s+weak\s+(?:at|in))\s+"
    r"|\s+(?:is\s+|are\s+)?(?:very\s+|really\s+|quite\s+)?"
    r"(?:hard|difficult|tough|tricky|confusing)(?:\s+for\s+(?:me|them|the\s+student))?\.?$",
    re.IGNORECASE,
)


# A request to the tutor is never a fact about the student: "What is the formula for electric
# current?" was kept as the goal "wants the formula for electric current", and "Give me an
# example of this from cricket" as the preference "wants examples from cricket", which then
# pushed cricket into answers nobody asked it in (30 Nov 2026). Kept when the student also says
# something about themselves ("I love cricket, can you use it?").
_REQUEST = re.compile(
    r"^\W*(?:please\s+)?(?:can|could|would|will)\s+you\b"
    r"|^\W*(?:please\s+)?(?:give|tell|show|explain|teach|help|make|describe|define|solve|find|"
    r"calculate|list|repeat)\b"
    r"|^\W*(?:what|why|how|when|where|which|who|whose)\b"
    r"|\?\W*$",
    re.IGNORECASE,
)
_FIRST_PERSON = re.compile(
    r"\b(?:i|i'm|im|i've|i'd|i'll|my|mine|myself|mujhe|mera|meri|mere|maine)\b", re.IGNORECASE
)


def is_request(quote: str) -> bool:
    """A question or request to the tutor that says nothing about the student themselves."""
    return bool(_REQUEST.search(quote.strip())) and not _FIRST_PERSON.search(quote)


def difficulty_topic(value: str) -> str | None:
    """The topic a learned difficulty names ("finds fractions hard": "fractions"); None when it
    says what the student did ("asks for clarification about protons") instead of a topic."""
    if _BEHAVIOUR.search(value):
        return None
    topic = " ".join(_DIFFICULTY_WRAP.sub("", value.strip()).split()).strip(" .")
    return topic or None


def validate_output(
    raw: str,
    student_message: str,
    *,
    now: datetime | None = None,
    event_ttl_days: int = 7,
    inferred_ttl_days: int = 30,
    goal_ttl_days: int = 90,
    unclassified_ids: frozenset[str] = frozenset(),
) -> ExtractionResult:
    """Keep only candidates supported verbatim by a safe student message."""
    document = _first_json_object(raw)
    if (
        not isinstance(document, dict)
        or "candidates" not in document
        or set(document) - {"candidates", "domain_classifications"}
    ):
        return ExtractionResult(())
    offered = document["candidates"]
    offered_classifications = document.get("domain_classifications", [])
    if not isinstance(offered, list) or not isinstance(offered_classifications, list):
        return ExtractionResult(())
    if _contains_unsafe_content(student_message):
        return ExtractionResult((), len(offered))

    moment = _utc(now or datetime.now(UTC))
    accepted: list[MemoryCandidate] = []
    rejected = max(0, len(offered) - 5)
    for candidate in offered[:5]:
        safe = _candidate(
            candidate,
            student_message,
            moment,
            event_ttl_days,
            inferred_ttl_days,
            goal_ttl_days,
        )
        if safe is None:
            rejected += 1
        else:
            accepted.append(safe)
    classifications: list[MemoryDomainClassification] = []
    for item in offered_classifications[:10]:
        if not isinstance(item, dict) or set(item) != {"memory_id", "domain"}:
            rejected += 1
            continue
        memory_id = item.get("memory_id")
        domain = item.get("domain")
        if (
            not isinstance(memory_id, str)
            or memory_id not in unclassified_ids
            or not isinstance(domain, str)
            or domain not in DOMAIN_CODES
            or domain == "unclassified"
        ):
            rejected += 1
            continue
        classifications.append(MemoryDomainClassification(memory_id, domain))
    return ExtractionResult(tuple(accepted), rejected, tuple(classifications))


def _first_json_object(raw: str) -> Any:
    decoder = json.JSONDecoder()
    for index, character in enumerate(raw):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(raw[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _candidate(
    value: object,
    message: str,
    now: datetime,
    event_ttl_days: int,
    inferred_ttl_days: int,
    goal_ttl_days: int,
) -> MemoryCandidate | None:
    if not isinstance(value, dict) or set(value) != _EXPECTED_FIELDS:
        return None

    kind = value.get("kind")
    statement_type = value.get("statement_type")
    persistence = value.get("persistence")
    key = value.get("key")
    fact = value.get("value")
    quote = value.get("evidence_quote")
    confidence = value.get("confidence")
    model_domain = value.get("domain")
    if not isinstance(kind, str) or kind not in ALLOWED_KINDS:
        return None
    if not isinstance(statement_type, str) or statement_type not in _ALLOWED_STATEMENTS:
        return None
    if not isinstance(persistence, str) or persistence not in _ALLOWED_PERSISTENCE:
        return None
    if (
        not isinstance(key, str)
        or not isinstance(fact, str)
        or not isinstance(quote, str)
        or not isinstance(model_domain, str)
        or model_domain not in DOMAIN_CODES
    ):
        return None
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, int | float)
        or not math.isfinite(confidence)
    ):
        return None

    value_limit = 80 if kind == "note" else 120
    normalized_value = " ".join(fact.split())[:value_limit].strip()
    normalized_key = (
        normalized_value.lower()[:80].rstrip()
        if kind == "note"
        else " ".join(key.lower().split())[:40].rstrip()
    )
    normalized_quote = quote[:160]
    if not normalized_key or not normalized_value or not quote.strip():
        return None
    if quote.casefold() not in message.casefold():
        return None
    if any(
        pattern.search(text)
        for text in (normalized_key, normalized_value, quote)
        for pattern in _SENSITIVE
    ):
        return None
    if any(
        _EMAIL.search(text) or _PHONE.search(text)
        for text in (normalized_key, normalized_value, quote)
    ):
        return None
    if _INSTRUCTION.search(normalized_value) or _INSTRUCTION.search(quote):
        return None
    if is_request(quote):
        return None

    score = min(1.0, max(0.0, float(confidence)))
    if score < 0.4:
        return None

    kind = (
        "event"
        if statement_type == "event" or kind == "event" or _PAST_EVENT.search(quote)
        else kind
    )
    if kind == "difficulty":
        # Only from the student's own words that something is hard, and stored as its topic.
        if statement_type != "explicit_self_report" or not _HARD_WORDS.search(quote):
            return None
        topic = difficulty_topic(normalized_value)
        if topic is None:
            return None
        normalized_value, normalized_key = topic, topic.lower()[:40].rstrip()
    expires_at: datetime | None = None
    if kind == "event":
        persistence = "temporary"
        expires_at = now + timedelta(days=event_ttl_days)
    elif statement_type == "inferred":
        score = min(score, 0.5)
        persistence = "temporary"
        expires_at = now + timedelta(days=inferred_ttl_days)
    elif kind == "goal" and _TEMPORARY_GOAL.search(f"{normalized_value} {quote}"):
        persistence = "temporary"
        expires_at = now + timedelta(days=goal_ttl_days)
    else:
        persistence = "persistent"

    status = (
        "active"
        if statement_type in {"explicit_self_report", "event"} and score >= 0.8
        else "candidate"
    )
    if statement_type == "inferred":
        status = "candidate"
    domain, domain_source = extracted_domain(
        kind, normalized_key, normalized_value, normalized_quote,
        model_domain, score,
    )

    return MemoryCandidate(
        kind=cast(MemoryKind, kind),
        norm_key=normalized_key,
        value=normalized_value,
        persistence=cast(MemoryPersistence, persistence),
        statement_type=cast(StatementType, statement_type),
        confidence=score,
        evidence_quote=normalized_quote,
        domain=domain,
        domain_source=cast(Literal["lexicon", "llm", "user", "unclassified"], domain_source),
        expires_at=expires_at,
        status=cast(Literal["candidate", "active"], status),
    )


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _contains_unsafe_content(text: str) -> bool:
    return (
        any(pattern.search(text) for pattern in _SENSITIVE)
        or _EMAIL.search(text) is not None
        or _PHONE.search(text) is not None
        or _INSTRUCTION.search(text) is not None
    )
