"""
Browsewright Batch Tester — 50 sites, full result capture + analysis.
Saves results to batch_results.json after every site (resumable).

Usage (from the repo root, with the package installed via `pip install -e .`):
  python examples/batch_test.py           # run all 50
  python examples/batch_test.py --report  # print analysis of saved results
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from browsewright import search
from browsewright._platform import suppress_pipe_errors

suppress_pipe_errors()

# ── 50 target sites ───────────────────────────────────────────────────────────

TARGETS: list[tuple[str, str]] = [
    # News
    ("https://news.ycombinator.com/", "what is the top story today"),
    ("https://techcrunch.com/", "what is the latest headline"),
    ("https://www.theverge.com/", "what is the latest tech news"),
    ("https://arstechnica.com/", "what is the top story today"),
    ("https://www.bbc.com/news", "what is the top news story"),
    # Search / AI tools
    ("https://www.algolia.com/", "what does this website do"),
    ("https://www.tavily.com/", "what does this website do"),
    ("https://www.perplexity.ai/", "what does this website do"),
    # SaaS infrastructure
    ("https://stripe.com/", "what does this website do"),
    ("https://www.twilio.com/", "what does this website do"),
    ("https://vercel.com/", "what does this website do"),
    ("https://www.netlify.com/", "what does this website do"),
    ("https://supabase.com/", "what does this website do"),
    ("https://www.mongodb.com/", "what does this website do"),
    ("https://redis.io/", "what does this website do"),
    ("https://www.elastic.co/", "what does this website do"),
    ("https://www.datadog.com/", "what does this website do"),
    # Dev tools
    ("https://github.com/", "what does this website do"),
    ("https://gitlab.com/", "what does this website do"),
    ("https://www.postman.com/", "what does this website do"),
    ("https://www.figma.com/", "what does this website do"),
    ("https://linear.app/", "what does this website do"),
    # E-commerce
    ("https://www.amazon.com/", "what does this website do"),
    ("https://www.ebay.com/", "what does this website do"),
    ("https://www.etsy.com/", "what does this website do"),
    ("https://www.shopify.com/", "what does this website do"),
    # Finance
    ("https://www.coinbase.com/", "what does this website do"),
    ("https://robinhood.com/", "what does this website do"),
    ("https://www.bloomberg.com/markets", "what is the current market summary"),
    # Research / education
    ("https://arxiv.org/", "what does this website do"),
    (
        "https://en.wikipedia.org/wiki/Artificial_intelligence",
        "what is artificial intelligence in one paragraph",
    ),
    ("https://www.coursera.org/", "what does this website do"),
    # AI companies
    ("https://openai.com/", "what does this website do"),
    ("https://www.anthropic.com/", "what does this website do"),
    ("https://huggingface.co/", "what does this website do"),
    ("https://stability.ai/", "what does this website do"),
    ("https://www.midjourney.com/", "what does this website do"),
    # Productivity / collaboration
    ("https://notion.so/", "what does this website do"),
    ("https://www.atlassian.com/", "what does this website do"),
    ("https://slack.com/", "what does this website do"),
    ("https://zoom.us/", "what does this website do"),
    ("https://www.dropbox.com/", "what does this website do"),
    # Cloud platforms
    ("https://aws.amazon.com/", "what does this website do"),
    ("https://cloud.google.com/", "what does this website do"),
    ("https://azure.microsoft.com/en-us/", "what does this website do"),
    # Community / publishing
    ("https://www.reddit.com/", "what does this website do"),
    ("https://dev.to/", "what does this website do"),
    ("https://medium.com/", "what does this website do"),
    ("https://www.producthunt.com/", "what does this website do"),
    ("https://hashnode.com/", "what does this website do"),
]

RESULTS_FILE = Path("batch_results.json")


# ── Single-site runner ────────────────────────────────────────────────────────


async def run_one(idx: int, url: str, goal: str) -> dict:
    """Run one site and return a flat record. search() returns a structured
    SearchResult, so tokens/stage come straight off it -- no log parsing."""
    t0 = time.time()
    record: dict = {
        "idx": idx,
        "url": url,
        "goal": goal,
        "result": "",
        "error": "",
        "log": "",
        "elapsed_s": 0.0,
        "tokens_in": 0,
        "tokens_out": 0,
        "shortcut": "",
        "success": False,
    }

    # BaseException catches asyncio.CancelledError from Chrome crashes;
    # KeyboardInterrupt is re-raised so Ctrl+C still works. 180s cap per site.
    TIMEOUT_S = 180
    try:
        res = await asyncio.wait_for(search(url, goal), timeout=TIMEOUT_S)
        record.update(
            result=res.answer,
            error=res.error,
            log=res.log,
            tokens_in=res.tokens_in,
            tokens_out=res.tokens_out,
            shortcut=res.stage,
            success=res.success,
        )
    except KeyboardInterrupt:
        raise
    except BaseException as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["shortcut"] = "crash"

    record["elapsed_s"] = round(time.time() - t0, 1)
    return record


# ── Batch runner ──────────────────────────────────────────────────────────────


async def run_batch() -> None:
    results: list[dict] = []

    if RESULTS_FILE.exists():
        with open(RESULTS_FILE) as f:
            results = json.load(f)
        done = {r["idx"] for r in results}
        print(f"\n[batch] Resuming — {len(done)} sites already done.")
    else:
        done = set()

    for idx, (url, goal) in enumerate(TARGETS, 1):
        if idx in done:
            print(f"[batch] [{idx:02d}/50] SKIP: {url}")
            continue

        print(f"\n{'#' * 60}")
        print(f"[batch] [{idx:02d}/50] {url}")
        print(f"[batch] Goal: {goal}")
        print("#" * 60)
        t0 = time.time()

        try:
            record = await run_one(idx, url, goal)
        except KeyboardInterrupt:
            raise
        except BaseException as exc:
            record = {
                "idx": idx,
                "url": url,
                "goal": goal,
                "result": "",
                "error": f"{type(exc).__name__}: {exc}",
                "log": "",
                "elapsed_s": round(time.time() - t0, 1),
                "tokens_in": 0,
                "tokens_out": 0,
                "shortcut": "crash",
                "success": False,
            }
            print(f"[batch] [{idx:02d}/50] CRASH: {exc}")

        results.append(record)

        with open(RESULTS_FILE, "w") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)

        status = "OK  " if record["success"] else "FAIL"
        tokens = record["tokens_in"] + record["tokens_out"]
        print(
            f"\n[batch] [{idx:02d}/50] {status} | "
            f"{record['elapsed_s']:.0f}s | "
            f"{tokens} tokens | "
            f"{record['shortcut']} | "
            f"{url}"
        )

        await asyncio.sleep(2)

    print_report(results)


# ── Report / analysis ─────────────────────────────────────────────────────────


def print_report(results: list[dict]) -> None:
    ok = [r for r in results if r["success"]]
    fail = [r for r in results if not r["success"]]

    # Group by shortcut type
    by_shortcut: dict[str, list[dict]] = {}
    for r in results:
        by_shortcut.setdefault(r["shortcut"], []).append(r)

    total_tokens = sum(r["tokens_in"] + r["tokens_out"] for r in results)
    avg_time = sum(r["elapsed_s"] for r in results) / max(len(results), 1)

    print("\n" + "=" * 72)
    print(f"  Browsewright BATCH TEST — {len(results)} sites")
    print("=" * 72)
    print(
        f"  Success : {len(ok)}/{len(results)}  ({100 * len(ok) // max(len(results), 1)}%)"
    )
    print(f"  Failed  : {len(fail)}")
    print(
        f"  Tokens  : {total_tokens:,} total  (~${total_tokens / 1_000_000 * 0.80:.3f} @ Haiku pricing)"
    )
    print(f"  Avg time: {avg_time:.1f}s per site")
    print()

    # Shortcut breakdown
    print("  Pre-flight breakdown:")
    for stage, items in sorted(by_shortcut.items()):
        pct = 100 * len(items) // max(len(results), 1)
        print(f"    {stage:<14}  {len(items):>2} sites ({pct}%)")

    # Per-site table
    print()
    print(f"  {'#':<4} {'URL':<42} {'Time':>6} {'Tokens':>7} {'Stage':<14} {'Status'}")
    print("  " + "-" * 68)
    for r in sorted(results, key=lambda x: x["idx"]):
        url_s = r["url"][:40]
        tokens = r["tokens_in"] + r["tokens_out"]
        status = "OK" if r["success"] else "FAIL"
        print(
            f"  {r['idx']:<4} {url_s:<42} {r['elapsed_s']:>5.0f}s "
            f"{tokens:>7} {r['shortcut']:<14} {status}"
        )

    # Failed sites detail
    if fail:
        print("\n  Failed sites:")
        for r in fail:
            print(f"    [{r['idx']:02d}] {r['url']}")
            print(f"         {r['error'][:80]}")

    # Token efficiency — top 5 fastest extractions
    ok_sorted = sorted(ok, key=lambda x: x["tokens_in"] + x["tokens_out"])
    print("\n  Most token-efficient (top 5):")
    for r in ok_sorted[:5]:
        tokens = r["tokens_in"] + r["tokens_out"]
        print(f"    [{r['idx']:02d}] {r['url'][:50]}  {tokens} tokens")

    # Slowest
    time_sorted = sorted(ok, key=lambda x: x["elapsed_s"], reverse=True)
    print("\n  Slowest sites (top 5):")
    for r in time_sorted[:5]:
        print(f"    [{r['idx']:02d}] {r['url'][:50]}  {r['elapsed_s']:.0f}s")

    print("=" * 72)


# ── CLI ───────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--report",
        action="store_true",
        help="Print analysis of saved batch_results.json without running new tests",
    )
    args = parser.parse_args()

    if args.report:
        if not RESULTS_FILE.exists():
            print("No batch_results.json found. Run without --report first.")
            sys.exit(1)
        with open(RESULTS_FILE) as f:
            results = json.load(f)
        print_report(results)
        return

    asyncio.run(run_batch())


if __name__ == "__main__":
    main()
