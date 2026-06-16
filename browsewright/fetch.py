"""
Browsewright — fetch_text(): get a page's raw text, no LLM.

This is the shared fetch primitive every task is built on. It runs the same
pre-flight pipeline as search() (API/archive shortcuts, then a real browser),
but returns the *raw page text* instead of an LLM-synthesized answer — so a
caller can run structured extraction, diffing, or sentiment on it.
"""

from __future__ import annotations

import gzip
from dataclasses import dataclass

import aiohttp

from .browser import BrowserSession
from .config import (
    DEFAULT_HEADLESS,
    DEFAULT_POLITE,
    DEFAULT_USE_COMMON_CRAWL,
    POLITE_USER_AGENT,
)
from .immune import ImmuneSystem
from .persona import PersonaManager
from .polite import is_allowed, rate_limit
from .preflight import PreflightPipeline


@dataclass
class FetchResult:
    text: str
    url: str
    stage: str  # "api" | "browser" | "common_crawl" | "blocked" | "error"
    vendor: str = "none"
    success: bool = True
    error: str = ""


async def fetch_text(
    url: str,
    *,
    headless: bool = DEFAULT_HEADLESS,
    polite: bool = DEFAULT_POLITE,
    use_common_crawl: bool = DEFAULT_USE_COMMON_CRAWL,
    persona_id: str | None = None,
) -> FetchResult:
    """Fetch the raw text of a page via the cheapest viable path."""
    if polite:
        if not await is_allowed(url, POLITE_USER_AGENT):
            return FetchResult(
                "", url, "blocked", success=False, error="disallowed by robots.txt"
            )
        await rate_limit(url)

    try:
        pf = await PreflightPipeline(
            polite=polite, use_common_crawl=use_common_crawl
        ).run(url, "fetch text")
    except Exception as exc:
        return FetchResult(
            "", url, "error", success=False, error=f"{type(exc).__name__}: {exc}"
        )

    # Archive shortcut
    if pf.shortcut_type == "common_crawl" and pf.data:
        return FetchResult(pf.data, url, "common_crawl", pf.vendor)

    # Open-API shortcut
    if pf.shortcut_type == "api" and pf.api_endpoint:
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    pf.api_endpoint, timeout=aiohttp.ClientTimeout(total=10)
                ) as r:
                    # Read raw bytes and handle gzip decompression if needed
                    data = await r.read()
                    # Check for gzip magic number (0x1f 0x8b)
                    if data[:2] == b"\x1f\x8b":
                        data = gzip.decompress(data)
                    body = data.decode("utf-8", errors="replace")
            if body:
                return FetchResult(body, url, "api", pf.vendor)
        except (aiohttp.ClientError, OSError):
            pass  # fall through to a real browser

    # Browser path — navigate once and read body text (no action loop)
    persona = PersonaManager().get_or_create(persona_id)
    browser = BrowserSession(
        persona, pf.vendor, ImmuneSystem(), origin_ip=pf.origin_ip, headless=headless
    )
    try:
        await browser.start()
        await browser.navigate(url)
        text = await browser.get_html()
        return FetchResult(
            text,
            url,
            "browser",
            pf.vendor,
            success=bool(text),
            error="" if text else "empty page text",
        )
    except Exception as exc:
        return FetchResult(
            "",
            url,
            "error",
            pf.vendor,
            success=False,
            error=f"{type(exc).__name__}: {exc}",
        )
    finally:
        await browser.stop()
