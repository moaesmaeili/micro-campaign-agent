"""Thin wrapper around the Claude API shared by every LLM step."""

from __future__ import annotations

import contextvars
import json
import threading
from dataclasses import dataclass, field
from functools import lru_cache

import anthropic

from .config import BETAS, FALLBACKS, MODEL


class LLMRefusal(RuntimeError):
    pass


# Claude Opus 5.5 list prices, USD per million tokens. Thinking is billed as output.
PRICE_PER_MTOK = {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00}


@dataclass
class Usage:
    """Tokens and cost of every Claude call made while this tracker is active."""
    calls: int = 0
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, u) -> None:
        with self._lock:
            self.calls += 1
            self.input += u.input_tokens or 0
            self.output += u.output_tokens or 0
            self.cache_read += getattr(u, "cache_read_input_tokens", 0) or 0
            self.cache_write += getattr(u, "cache_creation_input_tokens", 0) or 0

    @property
    def cost_usd(self) -> float:
        return sum(getattr(self, k) * v for k, v in PRICE_PER_MTOK.items()) / 1e6

    def summary(self) -> dict:
        return {"calls": self.calls, "input_tokens": self.input, "output_tokens": self.output,
                "cache_read_tokens": self.cache_read, "cache_write_tokens": self.cache_write,
                "cost_usd": round(self.cost_usd, 4)}


tracker: contextvars.ContextVar[Usage | None] = contextvars.ContextVar("usage_tracker", default=None)


@lru_cache(maxsize=1)
def client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def create(**kwargs):
    """messages.create with the project defaults (model, refusal fallback)."""
    response = client().beta.messages.create(
        model=MODEL, betas=BETAS, fallbacks=FALLBACKS, **kwargs
    )
    if (usage := tracker.get()) is not None:
        usage.add(response.usage)
    if response.stop_reason == "refusal":
        details = response.stop_details
        raise LLMRefusal(f"Model declined ({getattr(details, 'category', None)}): "
                         f"{getattr(details, 'explanation', '')}")
    return response


def structured(*, system: str, prompt: str, schema: dict, effort: str = "medium",
               max_tokens: int = 16000) -> dict:
    """One call that must return JSON matching `schema`."""
    response = create(
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    )
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Structured response was cut off at max_tokens.")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)
