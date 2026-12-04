"""Thin wrapper around the Claude API shared by every LLM step."""

from __future__ import annotations

import contextvars
import json
import threading
from dataclasses import dataclass, field
from functools import lru_cache

import anthropic

from .config import BETAS, FALLBACKS, HAIKU, MODEL, OPUS


class LLMRefusal(RuntimeError):
    pass


# List prices, USD per million tokens (5-minute cache writes). Thinking is billed as output.
# Haiku 5.5 prices are for prompts of 100K tokens or fewer, which covers every call here.
PRICES = {
    OPUS: {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    HAIKU: {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}


@dataclass
class Usage:
    """Tokens and cost of every Claude call made while this tracker is active."""
    calls: int = 0
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, u, model: str) -> None:
        tokens = {"input": u.input_tokens or 0, "output": u.output_tokens or 0,
                  "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
                  "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0}
        price = PRICES.get(model, PRICES[OPUS])
        with self._lock:
            self.calls += 1
            for k, v in tokens.items():
                setattr(self, k, getattr(self, k) + v)
            self.cost += sum(tokens[k] * price[k] for k in tokens) / 1e6

    @property
    def cost_usd(self) -> float:
        return self.cost

    def summary(self) -> dict:
        return {"calls": self.calls, "input_tokens": self.input, "output_tokens": self.output,
                "cache_read_tokens": self.cache_read, "cache_write_tokens": self.cache_write,
                "cost_usd": round(self.cost_usd, 4)}


tracker: contextvars.ContextVar[Usage | None] = contextvars.ContextVar("usage_tracker", default=None)


@lru_cache(maxsize=1)
def client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def create(model: str | None = None, **kwargs):
    """One message with the project defaults (model, refusal fallback on Opus). Streamed, so
    large max_tokens (e.g. three email versions at once) never hit the SDK's long-request limit."""
    model = model or MODEL
    extra = {"betas": BETAS, "fallbacks": FALLBACKS} if model == OPUS else {}
    with client().beta.messages.stream(model=model, **extra, **kwargs) as stream:
        response = stream.get_final_message()
    if (usage := tracker.get()) is not None:
        usage.add(response.usage, model)
    if response.stop_reason == "refusal":
        details = response.stop_details
        raise LLMRefusal(f"Model declined ({getattr(details, 'category', None)}): "
                         f"{getattr(details, 'explanation', '')}")
    return response


def structured(*, system: str, prompt: str, schema: dict, effort: str = "medium",
               max_tokens: int = 16000, model: str | None = None) -> dict:
    """One call that must return JSON matching `schema`."""
    response = create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    )
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Structured response was cut off at max_tokens.")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)
