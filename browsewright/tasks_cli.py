"""
Browsewright — task CLI. One command per product use case.

  bw-tasks enrich  "https://stripe.com"
  bw-tasks watch   "https://competitor.com/pricing"   [--slack URL]
  bw-tasks track   "https://www.amazon.com/dp/XXXX"   [--slack URL]
  bw-tasks brand   "Acme" "https://reddit.com/r/x" "https://news.site/y"
  bw-tasks form    "https://jobs.example.com/apply" --profile profile.json

Add --json to print raw JSON, --out FILE to save it, --no-headless to watch.
Also runnable as:  python -m browsewright.tasks_cli ...
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import sys
from pathlib import Path

from . import tasks
from ._platform import suppress_pipe_errors
from .notify import to_json_file


def _run(coro, verbose: bool):
    """Run a task coroutine, hiding pre-flight/browser logs unless --verbose so
    the end user sees only the plain-English result."""
    if verbose:
        return asyncio.run(coro)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        return asyncio.run(coro)


def _output(args, title: str, data: dict) -> None:
    saved_to = None
    if getattr(args, "out", None):
        saved_to = to_json_file(args.out, data)

    # --json: raw structured data for machines/pipelines.
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        return

    # Default: plain-English summary only. No JSON to interpret.
    print("\n" + "=" * 64)
    print(f"  {title}")
    print("-" * 64)
    if data.get("summary"):
        print(data["summary"])
    elif data.get("_error"):
        print(f"Could not complete: {data['_error']}")
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str)[:1200])
    print("=" * 64)
    if saved_to:
        print(f"Full details saved to {saved_to}")
    else:
        print("(add --json for the full data, or --out FILE to save it)")


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--slack", help="Slack incoming-webhook URL for alerts")
    p.add_argument("--no-headless", action="store_true", help="Show the browser")
    p.add_argument(
        "--aggressive",
        action="store_true",
        help="Disable polite mode (authorized testing only)",
    )
    p.add_argument("--json", action="store_true", help="Print raw JSON")
    p.add_argument("--out", help="Write the result JSON to this file")
    p.add_argument(
        "--verbose",
        action="store_true",
        help="Show pre-flight/browser logs (default: hidden)",
    )


def main() -> None:
    suppress_pipe_errors()

    parser = argparse.ArgumentParser(
        prog="bw-tasks", description="Browsewright product tasks"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_en = sub.add_parser(
        "enrich", help="Task 2: company URL -> CRM fields + email line"
    )
    p_en.add_argument("url")
    _common(p_en)

    p_wa = sub.add_parser("watch", help="Task 1: monitor a competitor page for changes")
    p_wa.add_argument("url")
    _common(p_wa)

    p_tr = sub.add_parser("track", help="Task 4: track a product's price/stock")
    p_tr.add_argument("url")
    _common(p_tr)

    p_br = sub.add_parser(
        "brand", help="Task 5: brand mentions + sentiment across sources"
    )
    p_br.add_argument("brand")
    p_br.add_argument("sources", nargs="+", help="One or more source URLs")
    _common(p_br)

    p_fo = sub.add_parser("form", help="Task 3: agentic form fill from a profile")
    p_fo.add_argument("url")
    p_fo.add_argument("--profile", required=True, help="Path to a profile JSON file")
    p_fo.add_argument("--no-submit", action="store_true", help="Fill but don't submit")
    _common(p_fo)

    args = parser.parse_args()
    headless = not getattr(args, "no_headless", False)
    polite = not getattr(args, "aggressive", False)
    verbose = getattr(args, "verbose", False)
    fetch_kw = dict(headless=headless, polite=polite)

    if args.cmd == "enrich":
        data = _run(tasks.enrich_lead(args.url, **fetch_kw), verbose)
        _output(args, "Lead Enrichment", data)

    elif args.cmd == "watch":
        data = _run(
            tasks.competitor_watch(args.url, slack_webhook=args.slack, **fetch_kw),
            verbose,
        )
        _output(args, "Competitor Watch", data)

    elif args.cmd == "track":
        data = _run(
            tasks.track_price(args.url, slack_webhook=args.slack, **fetch_kw), verbose
        )
        _output(args, "Price Tracker", data)

    elif args.cmd == "brand":
        data = _run(
            tasks.brand_monitor(
                args.brand, args.sources, slack_webhook=args.slack, **fetch_kw
            ),
            verbose,
        )
        _output(args, "Brand Monitor", data)

    elif args.cmd == "form":
        profile_path = Path(args.profile)
        if not profile_path.exists():
            print(f"Profile file not found: {profile_path}")
            sys.exit(1)
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        data = _run(
            tasks.fill_form(
                args.url,
                profile,
                submit=not args.no_submit,
                headless=headless,
                polite=polite,
            ),
            verbose,
        )
        _output(args, "Form Fill", data)


if __name__ == "__main__":
    main()
