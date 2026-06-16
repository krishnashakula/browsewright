"""
Browsewright — structured extraction: text/URL -> JSON matching a schema.

This is the primitive all five product tasks share. Instead of prose, it
returns a dict you can store, diff, score, or push to a CRM.
"""
from __future__ import annotations

import json
import re
from typing import Optional

import anthropic
from anthropic.types import TextBlock

from .config import FAST_MODEL
from .fetch import fetch_text

_client: Optional[anthropic.Anthropic] = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def _parse_json(raw: str) -> dict:
    raw = raw.strip().replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return {"_parse_error": raw[:500]}


async def llm_json(
    text: str,
    schema: dict,
    instruction: str = "",
    *,
    model: str = FAST_MODEL,
    max_tokens: int = 1500,
    max_chars: int = 12000,
) -> dict:
    """Extract JSON matching `schema` from `text`. `schema` is an example dict
    describing the desired shape (values are type hints, e.g. "string", 0,
    ["string"], or nested dicts)."""
    prompt = (
        f"{instruction or 'Extract the requested fields from the content below.'}\n\n"
        f"Return ONLY valid JSON matching this exact shape "
        f"(no prose, no markdown fences):\n{json.dumps(schema, indent=2)}\n\n"
        f"If a field is absent, use null or an empty array. Do not invent data.\n\n"
        f"Content:\n{text[:max_chars]}"
    )
    resp = _get_client().messages.create(
        model=model, max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = next((b.text for b in resp.content if isinstance(b, TextBlock)), "")
    data = _parse_json(raw)
    data.setdefault("_tokens", resp.usage.input_tokens + resp.usage.output_tokens)
    return data


async def extract_structured(
    url: str,
    schema: dict,
    instruction: str = "",
    **fetch_kw,
) -> dict:
    """Fetch `url` and extract structured JSON matching `schema`."""
    fr = await fetch_text(url, **fetch_kw)
    if not fr.success:
        return {"_error": fr.error or "fetch failed", "_stage": fr.stage, "_url": url}
    data = await llm_json(fr.text, schema, instruction)
    data["_meta"] = {"url": url, "stage": fr.stage, "vendor": fr.vendor}
    return data
