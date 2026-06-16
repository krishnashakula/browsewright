"""
Browsewright -- Orchestrator

Public entry point: search(url, goal, ...) -> SearchResult

Pre-flight decision tree (API / archive shortcuts) -> full browser session.
The CLI lives in cli.py; this module is import-safe (no global side effects).
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import random
import time
import urllib.parse

import aiohttp

from .browser import BrowserSession
from .cognition import CognitionEngine, TemporalDebtEngine, sample_archetype
from .config import (
    DEFAULT_HEADLESS,
    DEFAULT_POLITE,
    DEFAULT_USE_COMMON_CRAWL,
    POLITE_USER_AGENT,
)
from .immune import ImmuneSystem, SessionBudget
from .persona import PersonaManager
from .polite import is_allowed, rate_limit
from .preflight import PreflightPipeline
from .result import SearchResult

# Goal keywords that mean "interact with a form" rather than "read the page".
_FORM_GOAL_KEYWORDS = ("fill", "form", "submit", "sign up", "register", "enter the")


def _is_form_goal(goal: str) -> bool:
    g = goal.lower()
    return any(kw in g for kw in _FORM_GOAL_KEYWORDS)


# ── Core session runner ───────────────────────────────────────────────────────


async def run_browser_session(
    url: str,
    goal: str,
    vendor: str,
    origin_ip: str | None,
    persona_id: str | None,
    headless: bool = True,
    max_pages: int = 10,
) -> tuple[str, CognitionEngine | None]:
    """Run a full browser session. Returns (answer, cognition_engine).
    The engine is returned so the caller can read token usage."""
    mgr = PersonaManager()
    persona = mgr.get_or_create(persona_id)
    immune = ImmuneSystem()
    budget = SessionBudget.for_vendor(vendor)
    browser = BrowserSession(
        persona, vendor, immune, origin_ip=origin_ip, headless=headless
    )
    cognition = CognitionEngine(persona, goal)

    domain = urllib.parse.urlparse(url).netloc.removeprefix("www.")
    archetype = persona.archetype_for(domain)
    params = sample_archetype(archetype)

    print("\n[bw] -- Browser session " + "-" * 30)
    print(
        f"[bw] Vendor: {vendor}  |  Archetype: {archetype}  |  Persona: {persona.name}"
    )

    if vendor == "kasada":
        return (
            "[KASADA] Route this target through the "
            "Consent-Based Human Bridge (CHB) network -- DIY not viable in production.",
            cognition,
        )

    debt_engine = TemporalDebtEngine(persona.reading_wpm, params)

    try:
        await browser.start()
        current_url = url

        # Homepage warmup: visit root domain first to seed cookies and referrer
        # before landing on a deep URL (search/product pages check referrer/session)
        parsed_start = urllib.parse.urlparse(url)
        homepage = f"{parsed_start.scheme}://{parsed_start.netloc}"
        if url.rstrip("/") != homepage:
            print(f"[bw] Homepage warmup: {homepage}")
            await browser.navigate(homepage)
            # Check for interstitial on the homepage itself (Amazon bot challenge)
            warmup_scene = await browser.build_scene_graph()
            if warmup_scene.word_count < 80 and warmup_scene.screenshot_b64:
                click_text = await cognition.recover_from_interstitial(
                    warmup_scene.screenshot_b64
                )
                if click_text:
                    matches = warmup_scene.find(click_text)
                    if matches:
                        await browser.click_element(matches[0])
                    else:
                        await browser.click_text_anywhere(click_text)
                    await asyncio.sleep(3.0)
            await asyncio.sleep(random.uniform(1.5, 2.5))

        for page_num in range(max_pages):
            if budget.exhausted:
                print(f"[bw] Budget exhausted after {page_num} pages")
                break

            print(f"\n[bw] -- Page {page_num + 1}: {current_url[:80]}")
            t0 = time.monotonic()

            await browser.navigate(current_url)
            elapsed = time.monotonic() - t0

            html = await browser.get_html()
            scene = await browser.build_scene_graph()

            # ── Visual recovery ───────────────────────────────────────────────
            # Triggers when page looks stuck: low word count OR slow load (>8s).
            # Vision LLM looks at screenshot and identifies what to click to proceed.
            if scene.word_count < 80 or elapsed > 8.0:
                print(
                    f"[bw] Visual check triggered -- "
                    f"words={scene.word_count} elapsed={elapsed:.1f}s"
                )
                # Use scene screenshot if available, else take a fresh one
                visual_ss = scene.screenshot_b64 or await browser.screenshot_b64()
                if visual_ss:
                    click_text = await cognition.recover_from_interstitial(visual_ss)
                    if click_text:
                        matches = scene.find(click_text)
                        if matches:
                            print(f"[bw] Clicking: '{matches[0].text[:60]}'")
                            await browser.click_element(matches[0])
                        else:
                            print(f"[bw] JS fallback click: '{click_text}'")
                            await browser.click_text_anywhere(click_text)
                        await asyncio.sleep(3.0)
                        # If recovery navigated away (e.g. "home page" link on error page),
                        # update current_url so the next loop stays on the new page
                        # and lets the LLM use the search box rather than re-hitting the blocked URL.
                        new_url = await browser.get_current_url()
                        if new_url and new_url.rstrip("/") != current_url.rstrip("/"):
                            print(f"[bw] Recovery navigated to: {new_url[:80]}")
                            current_url = new_url
                        html = await browser.get_html()
                        scene = await browser.build_scene_graph()
                else:
                    print("[bw] Visual check: screenshot unavailable, continuing")
            # ─────────────────────────────────────────────────────────────────

            # Form-goal handling: if the user asked to fill/submit a form, do it
            # with JS autofill + submit (works when screenshots/scene-graph are
            # blind, as on ASP.NET WebForms). Then re-read so the flow below
            # extracts the *results* page.
            if page_num == 0 and _is_form_goal(goal):
                filled = await browser.autofill_form()
                if filled:
                    print(
                        f"[bw] Autofilled {len(filled)} field(s): "
                        f"{', '.join(filled[:8])}"
                    )
                    clicked = await browser.submit_form()
                    print(f"[bw] Submitted form via: '{clicked}'")
                    await asyncio.sleep(random.uniform(3.0, 5.0))
                    new_url = await browser.get_current_url()
                    if new_url:
                        current_url = new_url
                    html = await browser.get_html()
                    scene = await browser.build_scene_graph()
                    budget.record_action()
                else:
                    print(
                        "[bw] Form goal but no fillable fields found -- "
                        "continuing as normal extraction."
                    )

            # Blind-scene shortcut: CDP can't see the DOM (heavy JS, CF challenge frame,
            # etc.) but get_html() still returned real text. Skip decide() cycles and
            # extract directly -- avoids 3 wasted scroll decisions before the stuck guard.
            if scene.word_count == 0 and not scene.screenshot_b64 and len(html) > 200:
                print(
                    f"[bw] Blind scene -- using html text directly ({len(html)} chars)"
                )
                ss = await browser.screenshot_b64()
                answer = await cognition.extract(html, ss)
                print(f"\n[bw] -- Extracted --\n{answer}")
                budget.record_page()
                budget.record_action()
                persona.record_visit(domain)
                mgr.save(persona)
                return answer, cognition

            detection = immune.scan_page(200, current_url, html, elapsed, vendor)

            if detection:
                resp_action = await immune.respond(detection, browser, budget)
                if resp_action in ("abort", "swap_persona"):
                    print(f"[bw] Session terminated: {resp_action}")
                    break

            debt_engine.start_page(scene.word_count, scene.image_count)
            budget.record_page()
            persona.record_visit(domain)

            await debt_engine.pay_debt(browser)

            decision = await cognition.decide(scene, current_url, archetype)
            nav_action = decision.get("action", "scroll")

            if nav_action == "done":
                print("[bw] Goal achieved.")
                break

            elif nav_action == "extract":
                ss = await browser.screenshot_b64()
                answer = await cognition.extract(html, ss)
                print(f"\n[bw] -- Extracted --\n{answer}")
                budget.record_action()
                mgr.save(persona)
                return answer, cognition

            elif nav_action == "click":
                target_text = decision.get("target_text", "")
                matches = scene.find(target_text)
                if matches:
                    print(f"[bw] Clicking: '{matches[0].text[:50]}'")
                    await browser.click_element(matches[0])
                    budget.record_action()
                    await asyncio.sleep(1.0)
                    new_url = await browser.get_current_url()
                    if new_url:
                        current_url = new_url
                else:
                    print(f"[bw] Click target not found: '{target_text}' -- scrolling")
                    await browser.scroll(
                        400, float(params.get("scroll_velocity_px_s", 250))
                    )
                    budget.record_action()

            elif nav_action == "scroll":
                await browser.scroll(
                    500, float(params.get("scroll_velocity_px_s", 250))
                )
                budget.record_action()

            elif nav_action == "type":
                target_text = decision.get("target_text", "")
                value = decision.get("value", "")
                matches = scene.find(target_text)
                if matches and value:
                    await browser.click_element(matches[0])
                    await asyncio.sleep(0.3)
                    await browser.type_text(value)
                    budget.record_action()

            elif nav_action == "back":
                await browser.go_back()
                await asyncio.sleep(1.0)
                budget.record_action()

            await asyncio.sleep(random.uniform(0.3, 0.9))

        mgr.save(persona)
        data = cognition.state.data_found
        if data:
            return data, cognition

        return (
            f"Session complete ({page_num + 1} pages). Goal may not be fully achieved.",
            cognition,
        )

    finally:
        await browser.stop()


# ── Public entry point ────────────────────────────────────────────────────────


async def search(
    url: str,
    goal: str,
    persona_id: str | None = None,
    *,
    headless: bool = DEFAULT_HEADLESS,
    verbose: bool = False,
    polite: bool = DEFAULT_POLITE,
    use_common_crawl: bool = DEFAULT_USE_COMMON_CRAWL,
) -> SearchResult:
    """Extract information from a web page toward a goal.

    Args:
        url:    The page to read.
        goal:   What to find/extract (natural language).
        persona_id: Reuse a saved browsing persona (cookies/history). New if None.
        headless: Run Chrome without a visible window (default True; server-safe).
        verbose:  Stream diagnostic logs to stdout. When False (default), logs are
                  captured into the returned result's `.log` instead.
        polite:   Respect robots.txt, rate-limit per host, and do NOT bypass CDN
                  bot protection. Disable only for authorized testing.
        use_common_crawl: Probe the public Common Crawl archive first (off by default).

    Returns:
        SearchResult with `.answer`, `.success`, `.stage`, `.tokens_*`, etc.
    """
    if verbose:
        return await _search_inner(
            url, goal, persona_id, headless, polite, use_common_crawl
        )

    # Capture all the module's print() diagnostics instead of leaking to stdout.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        res = await _search_inner(
            url, goal, persona_id, headless, polite, use_common_crawl
        )
    res.log = buf.getvalue()
    return res


async def _search_inner(
    url: str,
    goal: str,
    persona_id: str | None,
    headless: bool,
    polite: bool,
    use_common_crawl: bool,
) -> SearchResult:
    t0 = time.monotonic()

    def finish(
        answer: str,
        *,
        success: bool,
        stage: str,
        vendor: str,
        eng: CognitionEngine | None = None,
        error: str = "",
    ) -> SearchResult:
        return SearchResult(
            answer=answer,
            url=url,
            goal=goal,
            success=success,
            stage=stage,
            vendor=vendor,
            tokens_in=eng.total_in if eng else 0,
            tokens_out=eng.total_out if eng else 0,
            elapsed_s=round(time.monotonic() - t0, 1),
            error=error,
        )

    print("\n[bw] " + "=" * 46)
    print("[bw] Browsewright -- Stack-Aware Contextual Engine")
    print(f"[bw] URL:  {url}")
    print(f"[bw] Goal: {goal}")
    print(f"[bw] Mode: {'polite' if polite else 'aggressive'} | headless={headless}")
    print("[bw] " + "=" * 46)

    # Polite gate: robots.txt + per-host rate limit, before touching the network.
    if polite:
        if not await is_allowed(url, POLITE_USER_AGENT):
            print("[bw] Blocked by robots.txt (polite mode) -- refusing to fetch.")
            return finish(
                f"Refused: {url} is disallowed by the site's robots.txt. "
                f"Re-run with polite=False only if you have authorization.",
                success=False,
                stage="blocked",
                vendor="none",
            )
        await rate_limit(url)

    try:
        pf = await PreflightPipeline(
            polite=polite, use_common_crawl=use_common_crawl
        ).run(url, goal)
    except Exception as exc:  # network/DNS failures in preflight
        return finish(
            "",
            success=False,
            stage="error",
            vendor="none",
            error=f"{type(exc).__name__}: {exc}",
        )

    mgr = PersonaManager()

    # Stage 1 hit -- Common Crawl
    if pf.shortcut_type == "common_crawl" and pf.data:
        print("\n[bw] [HIT] Shortcut: Common Crawl (zero browser, zero cost)")
        eng = CognitionEngine(mgr.get_or_create(persona_id), goal)
        answer = await eng.extract(pf.data, "")
        return finish(
            answer, success=True, stage="common_crawl", vendor=pf.vendor, eng=eng
        )

    # Stage 2 hit -- open API
    if pf.shortcut_type == "api" and pf.api_endpoint:
        print(f"\n[bw] [HIT] Shortcut: Open API ({pf.api_endpoint})")
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    pf.api_endpoint, timeout=aiohttp.ClientTimeout(total=10)
                ) as r:
                    body = await r.text()
            eng = CognitionEngine(mgr.get_or_create(persona_id), goal)
            answer = await eng.extract(body, "")
            return finish(answer, success=True, stage="api", vendor=pf.vendor, eng=eng)
        except (aiohttp.ClientError, OSError) as exc:
            print(f"[bw] API fetch failed: {exc} -- falling through to browser")

    # Stages 3+4 -- full browser session
    print(f"\n[bw] Full browser session required (vendor: {pf.vendor})")
    try:
        answer, eng = await run_browser_session(
            url=url,
            goal=goal,
            vendor=pf.vendor,
            origin_ip=pf.origin_ip,
            persona_id=persona_id,
            headless=headless,
        )
    except Exception as exc:
        return finish(
            "",
            success=False,
            stage="error",
            vendor=pf.vendor,
            error=f"{type(exc).__name__}: {exc}",
        )

    return finish(
        answer, success=bool(answer), stage="browser", vendor=pf.vendor, eng=eng
    )
