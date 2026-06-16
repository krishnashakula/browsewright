"""
Browsewright — Stack-Aware Contextual Engine.

A web-extraction engine for LLM agents: give it a URL and a goal, get back a
synthesized answer. It tries free shortcuts first (open APIs, archives) and
falls back to a real Chrome browser session for JS-heavy or protected pages.

Quick start:

    import asyncio
    from browsewright import search

    res = asyncio.run(search("https://news.ycombinator.com", "top story today"))
    print(res.answer)
    print(res.stage, res.tokens_total, f"{res.elapsed_s}s")

By default Browsewright runs in *polite* mode (respects robots.txt, rate-limits per host,
does not bypass CDN bot protection) and *headless* (no visible window). You are
responsible for complying with each site's Terms of Service.
"""

from __future__ import annotations

from .fetch import FetchResult, fetch_text
from .main import run_browser_session, search
from .result import SearchResult
from .schema_extract import extract_structured, llm_json
from .tasks import (
    brand_monitor,
    competitor_watch,
    enrich_lead,
    fill_form,
    monitor,
    track_price,
)

__version__ = "0.1.0"

__all__ = [
    # core
    "search",
    "run_browser_session",
    "SearchResult",
    "fetch_text",
    "FetchResult",
    "extract_structured",
    "llm_json",
    # product tasks
    "competitor_watch",
    "track_price",
    "enrich_lead",
    "brand_monitor",
    "fill_form",
    "monitor",
    "__version__",
]
