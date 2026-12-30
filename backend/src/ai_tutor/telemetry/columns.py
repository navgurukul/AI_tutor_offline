"""The `turns` columns: what each means, where its value comes from, and when it must be filled.

One table drives three things: the API's response model (so every field is documented in OpenAPI),
the docs, and the column contract that the tests enforce per scenario (`violations`).

Contract rules (who must be non-NULL; where a rule says "else NULL", NULL is required too):

    always               every row
    when_prompted        a prompt was built (the turn got past retrieval to the model call)
    when_retrieved       the turn reached retrieval
    when_answered        a model produced at least one word
    when_online          the online model answered
    when_local           the local model answered
    when_usage_reported  a model answered and its engine reported token counts
    on_failure           status is not completed (error_code), or failed (failed_stage)
    when_fallback        mode is hybrid_fallback
    never_required       may be NULL whatever happened
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

Row = Mapping[str, Any]
Facts = Mapping[str, Any]  # what a scenario knows: usage_reported, retrieval_ran, prompt_built


@dataclass(frozen=True)
class Column:
    name: str
    type: type
    rule: str
    description: str
    derived: str | None = None  # how it is computed when it is not read straight off the turn


def _answered(row: Row) -> bool:
    return row["answered_by"] != "none"


RULES: dict[str, Callable[[Row, Facts], bool]] = {
    "always": lambda row, facts: True,
    "when_prompted": lambda row, facts: bool(facts.get("prompt_built")),
    "when_retrieved": lambda row, facts: bool(facts.get("retrieval_reached")),
    "when_retrieval_ran": lambda row, facts: bool(facts.get("retrieval_ran")),
    "when_answered": lambda row, facts: _answered(row),
    "when_online": lambda row, facts: row["answered_by"] == "online",
    "when_local": lambda row, facts: row["answered_by"] == "local" and bool(facts.get("reports_local_timing", True)),
    "when_usage_reported": lambda row, facts: _answered(row) and bool(facts.get("usage_reported")),
    "on_failure": lambda row, facts: row["status"] != "completed",
    "on_failed": lambda row, facts: row["status"] == "failed",
    "when_fallback": lambda row, facts: row["mode"] == "hybrid_fallback",
    "when_online_failed": lambda row, facts: bool(row["online_attempted"]) and row["mode"] == "hybrid_fallback",
    "when_found": lambda row, facts: bool(row["passages_found"]),
    "when_cache_reported": lambda row, facts: _answered(row) and bool(facts.get("cache_reported")),
    "when_generation_measurable": lambda row, facts: (
        _answered(row) and bool(facts.get("usage_reported")) and (row["generation_ms"] or 0) > 0
    ),
    "never_required": lambda row, facts: False,
}

# Columns that must be NULL when their rule does not hold (a 0 or a guess there would be a lie).
MUST_BE_NULL_OTHERWISE = frozenset({
    "prefill_ms", "load_ms", "error_code", "failed_stage", "fallback_reason", "online_error_code",
    "ttft_ms", "generation_ms", "tokens_per_sec", "prompt_tokens", "completion_tokens",
    "cache_hit_tokens",
})

COLUMNS: tuple[Column, ...] = (
    Column("turn_id", str, "always", "The turn's id."),
    Column("session_id", str, "always", "The chat (session) the turn belongs to."),
    Column("profile_id", str, "always", "The student profile; an opaque id, never the name."),
    Column("device_id", str, "always", "This install's id (one UUID kept beside tutor.db)."),
    Column("seq", int, "always", "Position of the turn in its session, from 1."),
    Column("started_ms", int, "always", "UTC epoch milliseconds when the question was accepted."),
    Column("mode", str, "always", "online | hybrid_fallback | offline: the path the turn really took, from the provider, not the switch."),
    Column("answered_by", str, "always", "online | local | none (no model wrote a word: a fixed reply, or a failure before the first word)."),
    Column("online_attempted", bool, "always", "The online model was asked for this turn."),
    Column("online_error_code", str, "when_online_failed", "The online failure's code (LLM_UNAVAILABLE, LLM_TIMEOUT, FIRST_WORD_TIMEOUT, EMPTY_ANSWER...)."),
    Column("fallback_reason", str, "when_fallback", "network | limit_refused | timeout | empty | upstream_error | paused | not_ready."),
    Column("model", str, "always", "The model that actually answered, or 'none'."),
    Column("model_chain", str, "when_answered", "Models tried in order, comma separated, such as the online model then the local one."),
    Column("status", str, "always", "completed | cancelled (stopped, or never opened) | failed."),
    Column("error_code", str, "on_failure", "The error code for a failed turn; 'CANCELLED' for a cancelled one."),
    Column("failed_stage", str, "on_failed", "How far a failed turn got: accepted | retrieved (failed before the first word) | streaming | done."),
    Column("interaction", str, "when_retrieved", "How the tutor was told to reply (learning, follow_up, greeting...)."),
    Column("template_set", str, "always", "The prompt template set of the model that answered (or the local one)."),
    Column("question_chars", int, "always", "Length of the student's question in characters."),
    Column("answer_chars", int, "when_answered", "Length of the answer shown, in characters."),
    Column("history_messages", int, "when_prompted", "Earlier lines carried into the prompt: 2 per exchange (the student's and the tutor's).", "2 x exchanges included"),
    Column("history_chars", int, "when_prompted", "Characters of the history block in the prompt."),
    Column("history_truncated", bool, "when_prompted", "An older answer in the history was cut to the history limit."),
    Column("passages_found", int, "when_retrieved", "Textbook passages the search returned."),
    Column("passages_sent", int, "when_retrieved", "Passages given to the model after the budget."),
    Column("context_chars", int, "when_retrieved", "Characters of textbook text in the prompt."),
    Column("retrieval_ms", int, "when_retrieval_ran", "Time the search took. NULL when no search ran (0 ms is read as 'did not run').", "NULL for 0"),
    Column("top1_distance", float, "when_found", "Distance of the closest passage (lower is closer)."),
    Column("memories_injected", int, "when_answered", "Learned memories whose text is in the prompt the model got; 0 for a local answer (its prompt carries none); NULL if no model answered.", "values found in the exact prompt"),
    Column("memory_chars", int, "when_answered", "Characters of those memories."),
    Column("prompt_build_ms", int, "when_prompted", "Time to build the prompts."),
    Column("prompt_tokens", int, "when_usage_reported", "Prompt tokens the engine counted (cached ones included)."),
    Column("completion_tokens", int, "when_usage_reported", "Answer tokens the engine counted."),
    Column("cache_hit_tokens", int, "when_cache_reported", "Of prompt_tokens, those read from the provider's cache; NULL when the engine does not report it."),
    Column("ttft_ms", int, "when_answered", "Question accepted to the first word shown."),
    Column("prefill_ms", int, "when_local", "Local engine's prompt-reading time (measured). NULL for online answers."),
    Column("generation_ms", int, "when_answered", "Online: total_ms - ttft_ms (derived). Local: the engine's own measure.", "online: total_ms - ttft_ms"),
    Column("load_ms", int, "when_local", "Local engine's model load time (measured). NULL for online answers."),
    Column("total_ms", int, "always", "Question accepted to the turn's end, whatever its end (failed and cancelled turns too)."),
    Column("tokens_per_sec", float, "when_generation_measurable", "completion_tokens / generation_ms (derived); NULL when the generation time is 0 or unknown.", "completion_tokens * 1000 / generation_ms"),
    Column("guardrail_input", str, "never_required", "What the input check found, as a label; never text."),
    Column("guardrail_output", str, "never_required", "What the output check did: withdrawn, refused, dropped_contact, distress_card."),
)

BY_NAME = {column.name: column for column in COLUMNS}
NAMES = tuple(column.name for column in COLUMNS)


def violations(row: Row, facts: Facts) -> list[str]:
    """Where `row` breaks its column contract, given what the scenario knows. Empty is a pass."""
    problems = []
    for column in COLUMNS:
        required = RULES[column.rule](row, facts)
        value = row[column.name]
        unreported = (
            column.name == "generation_ms" and row["answered_by"] == "local"
            and not facts.get("reports_local_timing", True)
        )
        if required and value is None and column.name not in _OPTIONAL_WHEN_REQUIRED and not unreported:
            problems.append(f"{column.name} must be set ({column.rule})")
        if not required and value is not None and column.name in MUST_BE_NULL_OTHERWISE:
            problems.append(f"{column.name} must be NULL unless {column.rule}")
    return problems


# Required by their rule but the engine may legitimately say nothing.
_OPTIONAL_WHEN_REQUIRED = frozenset({"prefill_ms", "load_ms"})
