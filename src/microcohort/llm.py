"""Thin wrapper around the Claude API shared by every LLM step."""

from __future__ import annotations

import json
from functools import lru_cache

import anthropic

from .config import BETAS, FALLBACKS, MODEL


class LLMRefusal(RuntimeError):
    pass


@lru_cache(maxsize=1)
def client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def create(**kwargs):
    """messages.create with the project defaults (model, refusal fallback)."""
    response = client().beta.messages.create(
        model=MODEL, betas=BETAS, fallbacks=FALLBACKS, **kwargs
    )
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
