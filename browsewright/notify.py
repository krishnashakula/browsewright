"""
Browsewright — output adapters: where task results go (console / JSON file / Slack).

These are the "Action" leg of the fetch -> extract -> action pipeline.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import aiohttp


def to_console(title: str, data: Any) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def to_json_file(path: str, data: Any) -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    return str(p)


async def to_slack(webhook_url: str, text: str) -> bool:
    """POST a message to a Slack incoming webhook. Returns True on success."""
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                webhook_url,
                json={"text": text},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as r:
                return r.status < 300
    except (aiohttp.ClientError, OSError):
        return False
