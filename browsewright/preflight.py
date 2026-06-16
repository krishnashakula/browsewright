"""
Browsewright — Pre-flight Pipeline
4 stages run before any browser session is opened.

Stage 1 — Common Crawl     : free public archive, zero ToS risk, zero bot detection
Stage 2 — API Discovery    : probe for undocumented endpoints (GraphQL, Next.js, RSS)
Stage 3 — Origin IP Finder : bypass Cloudflare entirely if origin is exposed
Stage 4 — Stack Classifier : identify vendor so the right countermeasure profile is used
"""
from __future__ import annotations

import asyncio
import json
import re
import socket
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import aiohttp

from .config import (
    API_PROBE_PATHS,
    CC_DATA_BASE,
    CC_INDEX_URL,
    CC_MAX_AGE_DAYS,
    CF_IP_PREFIXES,
    VENDOR_BODY_SIGS,
    VENDOR_HEADER_SIGS,
)


@dataclass
class PreflightResult:
    url: str
    domain: str
    shortcut: bool = False
    shortcut_type: Optional[str] = None   # "common_crawl" | "api" | "origin_direct"
    data: Optional[str] = None            # raw HTML or API JSON
    vendor: str = "none"
    origin_ip: Optional[str] = None
    api_endpoint: Optional[str] = None
    meta: dict = field(default_factory=dict)


class PreflightPipeline:

    SUBDOMAINS_TO_PROBE = [
        "direct", "origin", "mail", "ftp", "cpanel",
        "webmail", "server", "host", "backend",
    ]

    def __init__(self, polite: bool = True, use_common_crawl: bool = False):
        # polite: skip the origin-IP bypass so we do NOT circumvent CDN bot
        #         protection. Disable only for authorized testing.
        # use_common_crawl: probe the public archive first. Off by default — it
        #         rarely hits on live sites and adds ~8s latency.
        self.polite = polite
        self.use_common_crawl = use_common_crawl

    async def run(self, url: str, goal: str) -> PreflightResult:
        parsed = urllib.parse.urlparse(url)
        domain = parsed.netloc.lstrip("www.")
        result = PreflightResult(url=url, domain=domain)

        print(f"[preflight] -- {domain} --")

        # Stage 1: Common Crawl (opt-in)
        if self.use_common_crawl:
            cc = await self._common_crawl(url)
            if cc:
                print(f"[preflight] [HIT] Stage 1 -- Common Crawl ({len(cc)} chars)")
                result.shortcut = True
                result.shortcut_type = "common_crawl"
                result.data = cc
                return result
            print("[preflight] [miss] Stage 1 -- Common Crawl")

        # Stage 2: API Discovery
        api = await self._discover_api(parsed.scheme, domain)
        if api:
            print(f"[preflight] [HIT] Stage 2 -- API: {api}")
            result.shortcut = True
            result.shortcut_type = "api"
            result.api_endpoint = api
            result.data = api
            return result
        print("[preflight] [miss] Stage 2 -- no open API found")

        # Stage 3: Origin IP — skipped in polite mode (do not bypass the CDN)
        origin = None
        if self.polite:
            print("[preflight] [skip] Stage 3 -- origin IP (polite mode)")
        else:
            origin = await self._find_origin_ip(domain)
            if origin:
                print(f"[preflight] [HIT] Stage 3 -- origin IP: {origin} (Cloudflare bypassed)")
                result.origin_ip = origin
            else:
                print("[preflight] [miss] Stage 3 -- origin IP hidden")

        # Stage 4: Stack Classification
        vendor = await self._classify(url, origin)
        result.vendor = vendor
        print(f"[preflight] [OK]  Stage 4 -- vendor: {vendor}")

        return result

    # ── Stage 1: Common Crawl ────────────────────────────────────────────────

    async def _common_crawl(self, url: str) -> Optional[str]:
        try:
            encoded = urllib.parse.quote_plus(url)
            idx_url = f"{CC_INDEX_URL}?url={encoded}&output=json&limit=1"

            async with aiohttp.ClientSession() as session:
                async with session.get(idx_url, timeout=aiohttp.ClientTimeout(total=8)) as r:
                    if r.status != 200:
                        return None
                    text = await r.text()

            if not text.strip():
                return None

            record = json.loads(text.strip().split("\n")[0])

            # Skip stale cache
            ts = record.get("timestamp", "")
            if ts:
                try:
                    crawl_dt = datetime.strptime(ts, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
                    age = (datetime.now(timezone.utc) - crawl_dt).days
                    if age > CC_MAX_AGE_DAYS:
                        return None
                except ValueError:
                    pass

            filename = record.get("filename")
            offset   = int(record.get("offset", 0))
            length   = int(record.get("length", 0))
            if not filename or length == 0:
                return None

            s3_url  = f"{CC_DATA_BASE}/{filename}"
            headers = {"Range": f"bytes={offset}-{offset + length - 1}"}

            async with aiohttp.ClientSession() as session:
                async with session.get(
                    s3_url, headers=headers,
                    timeout=aiohttp.ClientTimeout(total=15)
                ) as r:
                    if r.status not in (200, 206):
                        return None
                    raw = await r.read()

            text = raw.decode("utf-8", errors="replace")
            # Strip WARC headers, return HTML body
            if "\r\n\r\n" in text:
                parts = text.split("\r\n\r\n", 2)
                return parts[-1][:60_000] if len(parts) >= 2 else None

            return text[:60_000]

        except Exception as e:
            print(f"[preflight/cc] {e}")
            return None

    # ── Stage 2: API Discovery ───────────────────────────────────────────────

    async def _discover_api(self, scheme: str, domain: str) -> Optional[str]:
        base = f"{scheme}://{domain}"
        headers = {
            "Accept": "application/json, application/xml, application/rss+xml, */*",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        }

        async def probe(path: str) -> Optional[str]:
            url = f"{base}{path}"
            try:
                async with aiohttp.ClientSession() as s:
                    async with s.get(
                        url, headers=headers,
                        timeout=aiohttp.ClientTimeout(total=5),
                        allow_redirects=True,
                    ) as r:
                        if r.status != 200:
                            return None
                        ct = r.headers.get("Content-Type", "")
                        if not any(t in ct for t in ("json", "xml", "rss", "atom")):
                            return None
                        # Read a small snippet to reject structural-only files.
                        # Sitemaps contain only URLs — no extractable content.
                        snippet = (await r.content.read(512)).decode("utf-8", errors="replace")
                        if any(tag in snippet for tag in ("<sitemapindex", "<urlset")):
                            return None
                        return str(r.url)
            except Exception:
                pass
            return None

        # Check robots.txt for API hints first
        hints_found = False
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    f"{base}/robots.txt",
                    timeout=aiohttp.ClientTimeout(total=4)
                ) as r:
                    robots = await r.text()
                    if any(kw in robots.lower() for kw in ("api", "json", "graphql")):
                        hints_found = True
        except Exception:
            pass

        # Probe paths (parallel)
        tasks = [probe(p) for p in API_PROBE_PATHS]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for r in results:
            if isinstance(r, str):
                return r

        return None

    # ── Stage 3: Origin IP Finder ────────────────────────────────────────────

    async def _find_origin_ip(self, domain: str) -> Optional[str]:
        def is_cloudflare(ip: str) -> bool:
            return any(ip.startswith(pfx) for pfx in CF_IP_PREFIXES)

        def resolve(host: str) -> Optional[str]:
            try:
                ip = socket.gethostbyname(host)
                return None if is_cloudflare(ip) else ip
            except socket.gaierror:
                return None

        # Probe alternate subdomains synchronously in thread pool
        loop = asyncio.get_event_loop()
        candidates = [f"{sub}.{domain}" for sub in self.SUBDOMAINS_TO_PROBE]
        candidates.append(domain)  # bare domain sometimes differs from www

        tasks = [loop.run_in_executor(None, resolve, c) for c in candidates]
        results = await asyncio.gather(*tasks)

        for ip in results:
            if ip:
                # Verify it actually serves HTTP/HTTPS
                try:
                    async with aiohttp.ClientSession() as s:
                        async with s.get(
                            f"https://{ip}",
                            timeout=aiohttp.ClientTimeout(total=5),
                            ssl=False,
                        ) as r:
                            if r.status < 500:
                                return ip
                except Exception:
                    pass

        # Try crt.sh certificate transparency log for IP SANs
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    f"https://crt.sh/?q={domain}&output=json",
                    timeout=aiohttp.ClientTimeout(total=8),
                ) as r:
                    if r.status == 200:
                        certs = await r.json(content_type=None)
                        for cert in certs[:30]:
                            name = cert.get("name_value", "")
                            # Look for IPs in SANs
                            ips = re.findall(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b", name)
                            for ip in ips:
                                if not is_cloudflare(ip):
                                    return ip
        except Exception:
            pass

        return None

    # ── Stage 4: Stack Classifier ────────────────────────────────────────────

    async def _classify(self, url: str, origin_ip: Optional[str] = None) -> str:
        # If we have origin IP, Cloudflare is bypassed — but still classify for other vendors
        target = url
        if origin_ip:
            parsed = urllib.parse.urlparse(url)
            target = url.replace(parsed.netloc, origin_ip, 1)

        headers_req = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml,*/*",
        }

        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(
                    url,
                    headers=headers_req,
                    timeout=aiohttp.ClientTimeout(total=10),
                    allow_redirects=True,
                    ssl=False,
                ) as r:
                    resp_headers = {k.lower(): v.lower() for k, v in r.headers.items()}
                    body = (await r.text(errors="replace"))[:8000].lower()
                    status = r.status

            # Header-based vendor detection
            for sig, vendor in VENDOR_HEADER_SIGS.items():
                if any(h.startswith(sig) for h in resp_headers):
                    if vendor == "cloudflare":
                        # Distinguish free vs enterprise
                        enterprise_signals = (
                            "cf-mitigated" in resp_headers
                            or "bot_score" in body
                            or status in (403, 503)
                        )
                        return "cloudflare_enterprise" if enterprise_signals else "cloudflare_free"
                    return vendor

            # Body-based vendor detection
            for sig, vendor in VENDOR_BODY_SIGS.items():
                if sig in body:
                    return vendor

            return "none"

        except Exception as e:
            print(f"[preflight/classify] {e}")
            return "none"
