"""
Browsewright — Immune System + Adaptive Session Budget Manager

Immune System:  Monitors responses for detection signals.
                Responds with graceful, human-plausible behaviors — never hard abort.

Budget Manager: Per-vendor action/page limits (tighter in bot-majority 2026 world).
                Dynamic risk multiplier decremented on detection signals.
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field

from .config import (
    DETECTION_BODY_KEYWORDS,
    DETECTION_REDIRECT_KEYWORDS,
    DETECTION_STATUS_CODES,
    VENDOR_BUDGETS,
)

# ── Detection event ───────────────────────────────────────────────────────────


@dataclass
class DetectionEvent:
    ts: float
    signal_type: str  # "status_code" | "redirect" | "body_keyword" | "latency_spike"
    detail: str
    vendor: str


# ── Session Budget ─────────────────────────────────────────────────────────────


@dataclass
class SessionBudget:
    vendor: str
    max_pages: int
    max_actions_per_hour: int
    risk_multiplier: float = 1.0

    _pages_used: int = field(default=0, init=False, repr=False)
    _action_log: list[float] = field(default_factory=list, init=False, repr=False)

    @classmethod
    def for_vendor(cls, vendor: str) -> SessionBudget:
        cfg = VENDOR_BUDGETS.get(vendor, VENDOR_BUDGETS["none"])
        return cls(
            vendor=vendor,
            max_pages=cfg["max_pages"],
            max_actions_per_hour=cfg["max_actions_per_hour"],
        )

    def record_page(self) -> None:
        self._pages_used += 1

    def record_action(self) -> None:
        now = time.monotonic()
        self._action_log.append(now)
        # Prune older than 1 hour
        self._action_log = [t for t in self._action_log if now - t < 3600]

    def penalise(self, amount: float = 0.15) -> None:
        """Decrement risk multiplier on detection signal."""
        self.risk_multiplier = max(0.1, self.risk_multiplier - amount)

    @property
    def pages_remaining(self) -> int:
        limit = int(self.max_pages * self.risk_multiplier)
        return max(0, limit - self._pages_used)

    @property
    def actions_this_hour(self) -> int:
        return len(self._action_log)

    @property
    def actions_remaining_this_hour(self) -> int:
        limit = int(self.max_actions_per_hour * self.risk_multiplier)
        return max(0, limit - self.actions_this_hour)

    @property
    def exhausted(self) -> bool:
        return self.pages_remaining <= 0 or self.actions_remaining_this_hour <= 0


# ── Immune System ─────────────────────────────────────────────────────────────


class ImmuneSystem:
    def __init__(self):
        self._events: list[DetectionEvent] = []
        self._consecutive: int = 0  # consecutive anomalies without clean response

    # ── Signal checkers ───────────────────────────────────────────────────────

    def check_status(self, status: int, vendor: str) -> DetectionEvent | None:
        if status in DETECTION_STATUS_CODES:
            return self._log(
                DetectionEvent(
                    ts=time.monotonic(),
                    signal_type="status_code",
                    detail=str(status),
                    vendor=vendor,
                )
            )
        self._consecutive = 0
        return None

    def check_url(self, url: str, vendor: str) -> DetectionEvent | None:
        url_lower = url.lower()
        for kw in DETECTION_REDIRECT_KEYWORDS:
            if kw in url_lower:
                return self._log(
                    DetectionEvent(
                        ts=time.monotonic(),
                        signal_type="redirect",
                        detail=kw,
                        vendor=vendor,
                    )
                )
        self._consecutive = 0
        return None

    def check_body(self, body: str, vendor: str) -> DetectionEvent | None:
        body_lower = body[:4000].lower()
        for kw in DETECTION_BODY_KEYWORDS:
            if kw in body_lower:
                return self._log(
                    DetectionEvent(
                        ts=time.monotonic(),
                        signal_type="body_keyword",
                        detail=kw,
                        vendor=vendor,
                    )
                )
        self._consecutive = 0
        return None

    def check_latency(self, elapsed_s: float, vendor: str) -> DetectionEvent | None:
        if elapsed_s > 4.0:
            return self._log(
                DetectionEvent(
                    ts=time.monotonic(),
                    signal_type="latency_spike",
                    detail=f"{elapsed_s:.1f}s",
                    vendor=vendor,
                )
            )
        return None

    def _log(self, event: DetectionEvent) -> DetectionEvent:
        self._events.append(event)
        self._consecutive += 1
        print(
            f"[immune] WARN signal={event.signal_type} detail={event.detail} "
            f"vendor={event.vendor} consecutive={self._consecutive}"
        )
        return event

    # ── Response behaviors ────────────────────────────────────────────────────

    async def respond(
        self,
        event: DetectionEvent,
        browser,
        budget: SessionBudget,
    ) -> str:
        """
        React to a detection event.
        Returns: "continue" | "swap_persona" | "abort"
        """
        budget.penalise()

        if self._consecutive >= 3:
            print("[immune] 3 consecutive signals — persona exhausted, swap needed")
            return "swap_persona"

        if event.signal_type in ("status_code", "redirect"):
            await self._graceful_exit(browser)
            return "abort"

        if event.signal_type == "body_keyword":
            await self._distraction_pause(browser)
            return "continue"

        if event.signal_type == "latency_spike":
            await self._tab_switch_simulation()
            return "continue"

        return "continue"

    async def _graceful_exit(self, browser) -> None:
        """Persona 'gets bored' and leaves naturally."""
        print("[immune] Graceful exit — persona navigating away")
        # Scroll up slightly (reading to the top)
        try:
            await browser.scroll(-200, 200)
            await asyncio.sleep(random.uniform(1.0, 2.5))
        except Exception:
            pass

    async def _distraction_pause(self, browser) -> None:
        """Persona got distracted — pauses, moves mouse aimlessly."""
        print("[immune] Distraction pause")
        try:
            for _ in range(random.randint(1, 3)):
                x = random.uniform(200, 800)
                y = random.uniform(150, 500)
                await browser.mouse_move(x, y)
                await asyncio.sleep(random.uniform(0.5, 1.5))
        except Exception:
            pass

    async def _tab_switch_simulation(self) -> None:
        """Latency spike noted — skip extra pause, visual recovery handles it."""
        print(
            "[immune] Latency spike — skipping extra wait, visual recovery will check page"
        )

    # ── Scan a full page response ─────────────────────────────────────────────

    def scan_page(
        self,
        status: int,
        url: str,
        body: str,
        elapsed_s: float,
        vendor: str,
    ) -> DetectionEvent | None:
        """Run all checks; return first signal found (or None)."""
        return (
            self.check_status(status, vendor)
            or self.check_url(url, vendor)
            or self.check_body(body, vendor)
            or self.check_latency(elapsed_s, vendor)
        )

    @property
    def total_events(self) -> int:
        return len(self._events)

    @property
    def is_clean(self) -> bool:
        return self._consecutive == 0
