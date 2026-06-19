"""
Browsewright — Command-line interface.

  bw "https://example.com" "find the pricing"
  bw "https://news.ycombinator.com" "top story today"
  bw "https://example.com" "CEO name" --persona abc123
  bw "https://example.com" "prices" --no-headless --verbose
  bw --list-personas

Also runnable without installation:  python -m browsewright ...
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import sys

from . import __version__
from ._platform import suppress_pipe_errors
from .config import DEFAULT_USE_COMMON_CRAWL
from .main import search
from .persona import PersonaManager


def main() -> None:
    suppress_pipe_errors()

    parser = argparse.ArgumentParser(
        prog="bw",
        description="Browsewright -- give it a URL and a goal, get back an answer.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  bw "https://example.com" "find the pricing"
  bw "https://news.ycombinator.com" "top story today"
  bw "https://example.com" "CEO name" --persona abc123
  bw --list-personas
        """,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"browsewright {__version__}",
    )
    parser.add_argument("url", nargs="?", help="Target URL")
    parser.add_argument("goal", nargs="?", help="What to find or extract")
    parser.add_argument("--persona", help="Persona ID (creates new if omitted)")
    parser.add_argument(
        "--list-personas", action="store_true", help="List saved personas and exit"
    )
    parser.add_argument(
        "--no-headless",
        action="store_true",
        help="Show the Chrome window (default: headless)",
    )
    parser.add_argument(
        "--aggressive",
        action="store_true",
        help="Disable polite mode (ignore robots.txt, bypass CDN). "
        "Use only with authorization.",
    )
    parser.add_argument(
        "--common-crawl",
        action="store_true",
        default=DEFAULT_USE_COMMON_CRAWL,
        help="Probe the Common Crawl archive first",
    )
    parser.add_argument(
        "--verbose", action="store_true", help="Stream diagnostic logs during the run"
    )
    parser.add_argument(
        "--json", action="store_true", help="Print the full result as JSON"
    )

    args = parser.parse_args()

    if args.list_personas:
        personas = PersonaManager().list_personas()
        if not personas:
            print("No personas saved yet.")
        else:
            print("\n" + f"{'ID':<38} {'Name':<16} {'Created'}")
            print("-" * 70)
            for p in personas:
                dt = datetime.datetime.fromtimestamp(p["created"]).strftime("%Y-%m-%d")
                print(f"{p['id']:<38} {p['name']:<16} {dt}")
        return

    if not args.url or not args.goal:
        parser.print_help()
        sys.exit(1)

    res = asyncio.run(
        search(
            args.url,
            args.goal,
            args.persona,
            headless=not args.no_headless,
            verbose=args.verbose,
            polite=not args.aggressive,
            use_common_crawl=args.common_crawl,
        )
    )

    if args.json:
        import json

        print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
        return

    print("\n" + "=" * 60)
    print(f"RESULT  [{res.stage}]  {res.tokens_total} tokens  {res.elapsed_s}s")
    print("-" * 60)
    print(res.answer or res.error)
    print("=" * 60)


if __name__ == "__main__":
    main()
