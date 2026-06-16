"""
Browsewright — the five product tasks, all built on one pipeline.

    fetch_text  ->  structured extract  ->  diff / aggregate  ->  action

  Task 1  competitor_watch   monitor a rival's pricing/jobs/changelog
  Task 2  enrich_lead        company URL -> firmographics + cold-email line
  Task 3  fill_form          agentic, profile-aware form filling
  Task 4  track_price        e-commerce price/stock monitoring
  Task 5  brand_monitor      multi-source brand mentions + sentiment digest

Every task returns a plain dict (JSON-serializable) and optionally pushes a
Slack alert. Schedule any of them with cron / n8n / the /loop skill.
"""

from __future__ import annotations

import asyncio

from .browser import BrowserSession
from .config import DEFAULT_HEADLESS, DEFAULT_POLITE
from .immune import ImmuneSystem
from .notify import to_slack
from .persona import PersonaManager
from .preflight import PreflightPipeline
from .schema_extract import extract_structured, llm_json
from .snapshot import diff, load_snapshot, render_changes, save_snapshot

# ── Task 1 & 4: change monitoring ─────────────────────────────────────────────


def _baseline_summary(current: dict) -> str:
    """Plain-English recap of what was recorded on the first run."""
    parts = []
    for k, v in current.items():
        if str(k).startswith("_"):
            continue
        if isinstance(v, list):
            parts.append(f"{len(v)} {k.replace('_', ' ')}")
        elif v not in (None, "", []):
            parts.append(k.replace("_", " "))
    detail = ", ".join(parts) if parts else "page content"
    return (
        "Baseline recorded (" + detail + "). "
        "Nothing to compare yet — re-run later and changes will appear here."
    )


async def monitor(
    url: str,
    schema: dict,
    *,
    name: str | None = None,
    instruction: str = "",
    slack_webhook: str | None = None,
    **fetch_kw,
) -> dict:
    """Extract `schema` from `url`, diff against last run, alert on change.
    Generic engine behind competitor_watch (Task 1) and track_price (Task 4)."""
    name = name or url
    current = await extract_structured(url, schema, instruction, **fetch_kw)

    prev = load_snapshot(name)
    changes = diff(prev["data"], current) if prev else []
    save_snapshot(name, current)

    if prev is None:
        summary = _baseline_summary(current)
    elif not changes:
        summary = "No changes since the last check."
    else:
        summary = f"{len(changes)} change(s) detected:\n" + "\n".join(
            "  " + line for line in render_changes(changes)
        )

    result = {
        "url": url,
        "first_run": prev is None,
        "changed": bool(changes),
        "summary": summary,
        "changes": changes,
        "current": current,
    }
    if changes and slack_webhook:
        await to_slack(slack_webhook, f":eyes: {url}\n{summary}")
    return result


async def competitor_watch(url: str, **kw) -> dict:
    """Task 1 — watch a competitor's pricing/feature page for changes.

    Uses a per-plan schema so a single price change reads as
    'Pro.price: $20 -> $24' instead of flagging the whole list."""
    schema = {
        "plans": [{"name": "string", "price": "string", "key_features": ["string"]}],
        "promotions_or_changes": ["string"],
    }
    return await monitor(
        url,
        schema,
        instruction="Extract each pricing plan as a separate object with its "
        "name, its price, and the features listed under THAT plan. "
        "Also list any promotions or recently-announced changes.",
        **kw,
    )


async def track_price(url: str, **kw) -> dict:
    """Task 4 — track a product listing's price / stock / rating."""
    schema = {
        "product_name": "string",
        "price": "string",
        "currency": "string",
        "in_stock": "boolean",
        "rating": "string",
        "seller": "string",
    }
    return await monitor(
        url,
        schema,
        instruction="Extract the product name, current price, currency, whether "
        "it is in stock, the rating, and the seller.",
        **kw,
    )


# ── Task 2: lead enrichment ───────────────────────────────────────────────────


async def enrich_lead(url: str, **fetch_kw) -> dict:
    """Task 2 — turn a company URL into CRM-ready fields + a cold-email opener."""
    schema = {
        "company_name": "string",
        "one_line_description": "string",
        "industry": "string",
        "products_or_services": ["string"],
        "tech_stack_or_integrations": ["string"],
        "contact_email": "string",
        "contact_phone": "string",
        "social_links": ["string"],
        "recent_news_or_signals": ["string"],
        "icp_fit_score_1_to_10": "number",
        "personalized_cold_email_first_line": "string",
    }
    data = await extract_structured(
        url,
        schema,
        instruction=(
            "You are an SDR researching this company for outbound sales. "
            "Extract firmographic and contact data from their site, score how "
            "well they fit an ICP of mid-market SaaS buyers (1-10), and write ONE "
            "personalized cold-email opening line that references something "
            "specific and recent from their site. Do not invent contact details."
        ),
        **fetch_kw,
    )
    if "_error" not in data:
        signals = data.get("recent_news_or_signals") or []
        data["summary"] = (
            f"{data.get('company_name', 'Company')} — "
            f"{data.get('one_line_description', '')}\n"
            f"Industry: {data.get('industry', 'n/a')}  |  "
            f"ICP fit: {data.get('icp_fit_score_1_to_10', 'n/a')}/10\n"
            f"Signals: {', '.join(str(s) for s in signals[:3]) or 'none found'}\n"
            f'Cold-email opener: "{data.get("personalized_cold_email_first_line", "")}"'
        )
    return data


# ── Task 5: brand / reputation monitoring ─────────────────────────────────────


async def brand_monitor(
    brand: str,
    source_urls: list[str],
    *,
    slack_webhook: str | None = None,
    **fetch_kw,
) -> dict:
    """Task 5 — scan multiple sources for brand mentions + sentiment, then
    aggregate into a digest and alert on negative spikes."""
    schema = {
        "mentions": [
            {
                "snippet": "string",
                "sentiment": "positive|negative|neutral",
                "topic": "string",
            }
        ],
        "overall_sentiment": "positive|negative|neutral",
        "summary": "string",
    }
    per_source = []
    for u in source_urls:
        data = await extract_structured(
            u,
            schema,
            instruction=(
                f"Find mentions of the brand '{brand}' on this page. For each, "
                f"capture a short snippet, its sentiment, and the topic. If there "
                f"are no mentions, return an empty 'mentions' array."
            ),
            **fetch_kw,
        )
        data["_source"] = u
        per_source.append(data)

    mentions = [
        m for r in per_source for m in (r.get("mentions") or []) if isinstance(m, dict)
    ]
    negative = [
        m for m in mentions if str(m.get("sentiment", "")).lower() == "negative"
    ]

    if not mentions:
        summary = f"No mentions of '{brand}' found across {len(source_urls)} source(s)."
    else:
        line = (
            f"{len(mentions)} mention(s) of '{brand}' across "
            f"{len(source_urls)} source(s) — {len(negative)} negative."
        )
        if negative:
            line += "\nNegative:\n" + "\n".join(
                f"  - {m.get('snippet', '')[:160]}" for m in negative[:5]
            )
        summary = line

    digest = {
        "brand": brand,
        "sources_checked": len(source_urls),
        "total_mentions": len(mentions),
        "negative_count": len(negative),
        "summary": summary,
        "negative_mentions": negative,
        "all_mentions": mentions,
        "per_source": per_source,
    }
    if negative and slack_webhook:
        await to_slack(slack_webhook, f":warning: {summary}")
    return digest


# ── Task 3: agentic, context-aware form filling ───────────────────────────────


async def _map_profile_to_fields(fields: list[dict], profile: dict) -> dict:
    """Ask the LLM to map a profile onto detected form fields. Free-text fields
    (e.g. 'why do you want this role?') get tailored prose; selects get a valid
    option; numbers get numbers. Returns {field_key: value}."""
    import json

    schema = {f["key"]: "string" for f in fields}
    context = (
        "FORM FIELDS (key, type, label, options):\n"
        + json.dumps(fields, indent=2, ensure_ascii=False)
        + "\n\nAPPLICANT / COMPANY PROFILE:\n"
        + json.dumps(profile, indent=2, ensure_ascii=False)
    )
    return await llm_json(
        context,
        schema,
        instruction=(
            "Fill this web form using the profile. For each field key, return the "
            "best value: match the field's label and type, choose a valid option "
            "for selects, use a number where a number is expected, and write a "
            "concise tailored answer for free-text questions. Leave a field as an "
            "empty string if the profile has no suitable value. Do not fabricate "
            "emails, phone numbers, or IDs that aren't in the profile."
        ),
        max_tokens=1200,
    )


async def fill_form(
    url: str,
    profile: dict,
    *,
    submit: bool = True,
    headless: bool = DEFAULT_HEADLESS,
    polite: bool = DEFAULT_POLITE,
    persona_id: str | None = None,
) -> dict:
    """Task 3 — open a form, understand each field, fill it from `profile`,
    and (optionally) submit. Works on multi-field server-rendered forms where
    naive autofill fails."""
    pf = await PreflightPipeline(polite=polite).run(url, "fill form")
    persona = PersonaManager().get_or_create(persona_id)
    browser = BrowserSession(
        persona, pf.vendor, ImmuneSystem(), origin_ip=pf.origin_ip, headless=headless
    )
    try:
        await browser.start()
        await browser.navigate(url)

        fields = await browser.describe_form()
        if not fields:
            return {"url": url, "error": "no fillable form fields detected"}

        mapping = await _map_profile_to_fields(fields, profile)
        mapping = {
            k: v
            for k, v in mapping.items()
            if not k.startswith("_") and isinstance(v, (str, int, float)) and str(v)
        }
        set_keys = await browser.set_fields(mapping)

        clicked = ""
        result_preview = ""
        if submit:
            clicked = await browser.submit_form()
            await asyncio.sleep(3.0)
            result_preview = (await browser.get_html())[:1500]

        values = {k: mapping[k] for k in set_keys if k in mapping}
        filled_str = ", ".join(f"{k}={v}" for k, v in values.items()) or "no fields"
        if not submit:
            summary = f"Filled {len(values)} field(s) ({filled_str}); not submitted."
        else:
            signal = _result_signal(result_preview)
            summary = (
                f"Filled {len(values)} field(s) ({filled_str}); "
                f"submitted via '{clicked or 'n/a'}'. {signal}"
            )

        return {
            "url": url,
            "summary": summary,
            "fields_detected": fields,
            "values_filled": values,
            "submitted_via": clicked,
            "result_preview": result_preview,
        }
    finally:
        await browser.stop()


def _result_signal(preview: str) -> str:
    """Pull a human signal out of a results page (record count / error)."""
    import re

    if not preview:
        return "No result text captured."
    low = preview.lower()
    if "error" in low or "oops" in low:
        return "The site returned an error page (the values may be invalid)."
    m = re.search(r"page\s+\d+\s+of\s+(\d[\d,]*)", preview, re.I)
    if m:
        return f"Results returned ({m.group(0)})."
    m = re.search(
        r"(\d[\d,]{2,})\s+(?:total\s+)?(?:records|results|matches)", preview, re.I
    )
    if m:
        return f"Results returned ({m.group(1)} matches)."
    return "Submitted; result page captured (see result_preview)."
