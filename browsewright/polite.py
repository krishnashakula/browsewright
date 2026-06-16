"""
Browsewright — Polite mode: robots.txt respect + per-host rate limiting.

When polite mode is enabled (the default for public/library use), Browsewright:
  - checks robots.txt and refuses to fetch disallowed paths,
  - enforces a minimum interval between requests to the same host,
  - skips the origin-IP bypass that circumvents CDN bot protection.

This is opt-out (`polite=False`) for authorized testing where you control
the target or have explicit permission.
"""
from __future__ import annotations

import asyncio
import time
import urllib.parse
import urllib.robotparser
from typing import Optional

from .config import POLITE_MIN_INTERVAL_S, POLITE_USER_AGENT

# Per-host timestamp of the last request we made (process-global).
_last_request: dict[str, float] = {}

# Cache of parsed robots.txt per host so we fetch each at most once.
_robots_cache: dict[str, Optional[urllib.robotparser.RobotFileParser]] = {}


async def rate_limit(url: str, min_interval_s: float = POLITE_MIN_INTERVAL_S) -> None:
    """Sleep if we contacted this host less than `min_interval_s` ago."""
    host = urllib.parse.urlparse(url).netloc
    now = time.monotonic()
    last = _last_request.get(host)
    if last is not None:
        wait = min_interval_s - (now - last)
        if wait > 0:
            await asyncio.sleep(wait)
    _last_request[host] = time.monotonic()


def _load_robots(host_url: str) -> Optional[urllib.robotparser.RobotFileParser]:
    """Fetch and parse robots.txt for a host. Returns None if unavailable
    (in which case we treat the site as allow-all, per convention)."""
    parsed = urllib.parse.urlparse(host_url)
    host = parsed.netloc
    if host in _robots_cache:
        return _robots_cache[host]

    robots_url = f"{parsed.scheme}://{host}/robots.txt"
    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(robots_url)
    try:
        rp.read()  # synchronous; small file, runs in executor by caller
    except Exception:
        _robots_cache[host] = None
        return None
    _robots_cache[host] = rp
    return rp


async def is_allowed(url: str, user_agent: str = POLITE_USER_AGENT) -> bool:
    """Return True if robots.txt permits fetching `url` for `user_agent`.
    Missing/unreadable robots.txt is treated as allowed (standard behavior)."""
    loop = asyncio.get_event_loop()
    rp = await loop.run_in_executor(None, _load_robots, url)
    if rp is None:
        return True
    try:
        return rp.can_fetch(user_agent, url)
    except Exception:
        return True
