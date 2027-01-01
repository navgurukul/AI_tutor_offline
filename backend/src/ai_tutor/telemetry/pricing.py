"""Prices from pricing.toml, read when a cost is asked for.

    [[model]]
    name = "deepseek-flash"          # the model's name without its provider prefix
    effective = "2026-01-01"         # applies to turns from this date (UTC); the latest earlier one wins
    input = 0.00                      # USD per million prompt tokens (not cached)
    output = 0.00                     # USD per million completion tokens
    cache_hit = 0.00                  # USD per million prompt tokens read from the cache

A model with no price gives a cost of None, never 0. A local turn's "shadow" cost prices its
tokens as `telemetry.shadow_model` would have billed them, and is always labelled estimated, not
billed. Tokens the engine did not report give None as well.
"""

import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SHIPPED = Path(__file__).with_name("pricing.toml")
SHADOW_NOTE = "estimated, not billed"


@dataclass(frozen=True)
class Price:
    name: str
    effective_ms: int
    input: float
    output: float
    cache_hit: float | None


class Pricing:
    def __init__(self, prices: list[Price]) -> None:
        self._prices = sorted(prices, key=lambda price: price.effective_ms)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Pricing":
        target = Path(path) if path else SHIPPED
        try:
            data = tomllib.loads(target.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            return cls([])
        prices = []
        for entry in data.get("model", []):
            try:
                prices.append(
                    Price(
                        str(entry["name"]),
                        _day_ms(str(entry["effective"])),
                        float(entry["input"]),
                        float(entry["output"]),
                        float(entry["cache_hit"]) if "cache_hit" in entry else None,
                    )
                )
            except (KeyError, ValueError, TypeError):
                continue  # a malformed entry is a missing price, not an error
        return cls(prices)

    def price(self, model: str, at_ms: int) -> Price | None:
        name = model.split(":", 1)[1] if ":" in model else model
        found = None
        for price in self._prices:
            if price.name == name and price.effective_ms <= at_ms:
                found = price
        return found

    def cost(
        self, model: str, at_ms: int, prompt_tokens: int | None,
        completion_tokens: int | None, cache_hit_tokens: int | None,
    ) -> float | None:
        price = self.price(model, at_ms)
        if price is None or prompt_tokens is None or completion_tokens is None:
            return None
        cached = cache_hit_tokens or 0
        if cached and price.cache_hit is None:
            return None  # cannot price the cached part: say so rather than guess
        fresh = max(prompt_tokens - cached, 0)
        total = fresh * price.input + completion_tokens * price.output
        if cached and price.cache_hit is not None:
            total += cached * price.cache_hit
        return total / 1_000_000


def turn_cost(
    pricing: Pricing, shadow_model: str, row: Any
) -> dict[str, Any]:
    """The cost of one `turns` row (any mapping with the columns): billed for an online answer,
    shadow for a local one, None where nothing can be said."""
    billed = shadow = None
    if row["answered_by"] == "online":
        billed = pricing.cost(
            row["model"], row["started_ms"], row["prompt_tokens"], row["completion_tokens"], row["cache_hit_tokens"]
        )
    elif row["answered_by"] == "local":
        shadow = pricing.cost(
            shadow_model, row["started_ms"], row["prompt_tokens"], row["completion_tokens"], row["cache_hit_tokens"]
        )
    return {"billed_usd": billed, "shadow_usd": shadow, "shadow_note": SHADOW_NOTE if shadow is not None else None}


def _day_ms(value: str) -> int:
    return int(datetime.fromisoformat(value).replace(tzinfo=UTC).timestamp() * 1000)
