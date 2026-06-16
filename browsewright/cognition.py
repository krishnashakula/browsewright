"""
Browsewright — Cognition Engine (System 2 + Temporal Debt + Archetypes)

System 2 (Slow Brain): LLM called only at genuine decision junctions.
                        Maintains narrative scratchpad + goal state.
                        ~5 calls per session, never per-action.

Temporal Debt Engine:   Tracks expected vs. actual dwell time.
                        Pays debt via re-scrolls, micro-pauses, false hovers.

Archetype Sampler:      Per-domain behavioral parameter sampling from
                        ARCHETYPES distributions.
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from dataclasses import dataclass, field

import anthropic
from anthropic.types import TextBlock

from .browser import BrowserSession, SceneGraph
from .config import ARCHETYPES, FAST_MODEL
from .persona import Persona

# ── Narrative / Scratchpad ────────────────────────────────────────────────────


@dataclass
class CognitionState:
    goal: str
    persona_story: str  # "grad student researching X" — generated once
    scratchpad: list[str] = field(default_factory=list)  # running LLM notes
    pages_visited: int = 0
    data_found: str | None = None
    done: bool = False

    def add_note(self, note: str) -> None:
        self.scratchpad.append(f"[p{self.pages_visited}] {note}")
        if len(self.scratchpad) > 20:
            self.scratchpad = self.scratchpad[-20:]  # keep last 20

    def context_summary(self) -> str:
        return "\n".join(self.scratchpad[-6:]) if self.scratchpad else "(no notes yet)"


# ── Temporal Debt Engine ──────────────────────────────────────────────────────


class TemporalDebtEngine:
    """
    Tracks how much human time *should* have elapsed on the current page
    given its word count, image count, and form fields.
    Pays off debt through injected pauses in the motor layer.
    """

    def __init__(self, reading_wpm: int, archetype_params: dict):
        self._reading_wpm = reading_wpm
        self._params = archetype_params
        self._page_start: float = 0.0
        self._expected_s: float = 0.0
        self._debt_s: float = 0.0

    def start_page(
        self, word_count: int, image_count: int, form_fields: int = 0
    ) -> None:
        self._page_start = time.monotonic()
        # params are already-sampled floats (from sample_archetype), not tuples
        dwell_mult = float(self._params.get("dwell_multiplier", 1.0))
        image_dwell = float(self._params.get("image_dwell_s", 1.5))

        read_time = (word_count / max(self._reading_wpm, 1)) * 60  # seconds
        img_time = image_count * image_dwell
        form_time = form_fields * 4.5
        self._expected_s = (read_time + img_time + form_time) * dwell_mult

    def current_debt(self) -> float:
        elapsed = time.monotonic() - self._page_start
        self._debt_s = max(0.0, self._expected_s - elapsed)
        return self._debt_s

    async def pay_debt(self, browser: BrowserSession) -> None:
        """Pay off temporal debt with human-plausible actions."""
        debt = self.current_debt()
        if debt < 0.5:
            return

        print(f"[temporal_debt] Paying {debt:.1f}s of debt")
        paid = 0.0

        while paid < debt:
            action = random.choices(
                ["pause", "re_scroll", "false_hover"],
                weights=[0.5, 0.35, 0.15],
            )[0]

            if action == "pause":
                t = random.uniform(0.4, min(2.0, debt - paid))
                await asyncio.sleep(t)
                paid += t

            elif action == "re_scroll":
                px = random.randint(80, 300)
                v = max(50, float(self._params.get("scroll_velocity_px_s", 200.0)))
                await browser.scroll(-px, v)  # scroll back up slightly
                await asyncio.sleep(random.uniform(0.3, 0.8))
                await browser.scroll(px, v)  # then back down
                paid += 1.0

            elif action == "false_hover":
                # Move mouse to random screen area (reading distraction)
                x = random.uniform(100, 900)
                y = random.uniform(100, 600)
                await browser.mouse_move(x, y)
                await asyncio.sleep(random.uniform(0.2, 0.6))
                paid += 0.4


# ── System 2: LLM Slow Brain ─────────────────────────────────────────────────


class CognitionEngine:
    def __init__(self, persona: Persona, goal: str):
        self.persona = persona
        self.goal = goal
        self._client = anthropic.Anthropic()
        self._state = CognitionState(
            goal=goal,
            persona_story=self._build_story(persona, goal),
        )
        self._call_count = 0
        self._scroll_streak = 0
        self._scroll_streak_url = ""
        self._total_in = 0  # session input tokens
        self._total_out = 0  # session output tokens

    def _log_usage(self, resp: anthropic.types.Message, label: str) -> None:
        """Print per-call token counts and running session total."""
        inp = resp.usage.input_tokens
        out = resp.usage.output_tokens
        self._total_in += inp
        self._total_out += out
        print(
            f"[tokens] {label} | in={inp} out={out} "
            f"| session in={self._total_in} out={self._total_out} "
            f"total={self._total_in + self._total_out}"
        )

    def _build_story(self, persona: Persona, goal: str) -> str:
        traits = [
            random.choice(
                ["slightly impatient", "methodical", "curious", "time-pressed"]
            ),
            random.choice(
                [
                    "uses Ctrl+F often",
                    "reads headlines first",
                    "tends to skim",
                    "reads thoroughly",
                ]
            ),
        ]
        return (
            f"You are '{persona.name}', a real person browsing the web. "
            f"Reading speed: {persona.reading_wpm} WPM. "
            f"Traits: {', '.join(traits)}. "
            f"Your goal: {goal}"
        )

    # ── Decision junction: choose what to do on a page ───────────────────────

    async def decide(
        self,
        scene: SceneGraph,
        current_url: str,
        archetype: str,
    ) -> dict:
        """
        Returns a decision dict:
          { "action": "click"|"scroll"|"type"|"extract"|"done"|"back",
            "target_text": str,   # for click/type
            "value": str,         # for type
            "reason": str }
        """
        self._state.pages_visited += 1
        self._call_count += 1

        # No coords — LLM needs text identity, not pixel position
        el_summary = "\n".join(
            f"[{i}] <{e.tag}> '{e.text[:50]}'"
            for i, e in enumerate(scene.elements[:20])
        )

        page_excerpt = scene.page_text[:600] if scene.page_text else ""

        prompt = (
            f"{self._persona_context()}\n"
            f"URL: {current_url} | {scene.word_count}w {scene.image_count}img\n\n"
            f"Content:\n{page_excerpt}\n\n"
            f"Elements:\n{el_summary}\n\n"
            f"Notes:\n{self._state.context_summary()}\n\n"
            f'JSON only: {{"action":"click|scroll|type|extract|done|back",'
            f'"target_text":"","value":"","note":"","reason":""}}\n'
            f"Rules: extract=answer visible now, done=goal complete, "
            f"scroll=no relevant content yet, never click honeypots."
        )
        model = FAST_MODEL

        resp = self._client.messages.create(
            model=model,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        self._log_usage(resp, f"decide call={self._call_count} model={model}")

        raw = next(
            (b.text for b in resp.content if isinstance(b, TextBlock)), ""
        ).strip()
        # Strip markdown code fences if present
        raw = raw.replace("```json", "").replace("```", "").strip()

        try:
            decision = json.loads(raw)
        except json.JSONDecodeError:
            decision = {
                "action": "scroll",
                "target_text": "",
                "value": "",
                "note": "parse error",
                "reason": "fallback scroll",
            }

        # Scroll-stuck guard: force extract after 3 consecutive scrolls on same URL
        if decision.get("action") == "scroll":
            if current_url == self._scroll_streak_url:
                self._scroll_streak += 1
            else:
                self._scroll_streak = 1
                self._scroll_streak_url = current_url
            if self._scroll_streak >= 3:
                print("[s2] scroll-stuck guard triggered — forcing extract")
                decision["action"] = "extract"
                self._scroll_streak = 0
        else:
            self._scroll_streak = 0
            self._scroll_streak_url = ""

        note = decision.get("note", "")
        if note:
            self._state.add_note(note)

        print(
            f"[s2] action={decision.get('action')} | {decision.get('reason', '')[:60]}"
        )
        return decision

    # ── Visual interstitial recovery ──────────────────────────────────────────

    async def recover_from_interstitial(self, screenshot_b64: str) -> str:
        """
        Vision call: look at the screenshot and return the exact button/link text
        to click to get past a challenge page, popup, or bot interstitial.
        Returns empty string if nothing actionable is found.
        """
        if not screenshot_b64:
            return ""
        content: list[dict] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": screenshot_b64,
                },
            },
            {
                "type": "text",
                "text": (
                    "This browser screenshot shows an interstitial, challenge, popup, "
                    "or bot-detection page blocking access to the real content.\n\n"
                    "What is the EXACT text of the button or link I should click to "
                    "proceed past this page? Reply with ONLY the button/link text, "
                    "nothing else. If there is nothing to click, reply: NONE"
                ),
            },
        ]
        resp = self._client.messages.create(
            model=FAST_MODEL,
            max_tokens=60,
            messages=[{"role": "user", "content": content}],  # type: ignore[arg-type]
        )
        self._log_usage(resp, f"visual_recovery model={FAST_MODEL}")
        answer = next(
            (b.text for b in resp.content if isinstance(b, TextBlock)), "NONE"
        ).strip()
        print(f"[visual_recovery] LLM identified: '{answer}'")
        return "" if answer.upper() == "NONE" else answer

    # ── Extract goal data from current page ───────────────────────────────────

    async def extract(self, html: str, screenshot_b64: str) -> str:
        """Use vision + text to extract the goal answer from the current page."""
        content: list[dict] = []

        # Only include screenshot when text alone is thin (< 300 chars).
        # Rich text pages don't need vision tokens to extract facts.
        page_text = html[:4000] if html else ""
        if screenshot_b64 and len(page_text) < 300:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": screenshot_b64,
                    },
                }
            )
        content.append(
            {
                "type": "text",
                "text": (
                    f"Goal: {self.goal}\n\n"
                    f"Extract the information needed to achieve this goal "
                    f"from the page content below. Be concise and factual.\n\n"
                    f"Page content:\n{page_text}"
                ),
            }
        )

        resp = self._client.messages.create(
            model=FAST_MODEL,
            max_tokens=1024,
            messages=[{"role": "user", "content": content}],  # type: ignore[arg-type]
        )
        self._log_usage(resp, f"extract model={FAST_MODEL}")
        result = next(
            (b.text for b in resp.content if isinstance(b, TextBlock)), ""
        ).strip()
        self._state.data_found = result
        return result

    # ── Persona narrative context ─────────────────────────────────────────────

    def _persona_context(self) -> str:
        return (
            f"PERSONA: {self._state.persona_story}\n"
            f"GOAL: {self._state.goal}\n"
            f"Pages visited this session: {self._state.pages_visited}"
        )

    @property
    def state(self) -> CognitionState:
        return self._state

    @property
    def llm_calls(self) -> int:
        return self._call_count

    @property
    def total_in(self) -> int:
        return self._total_in

    @property
    def total_out(self) -> int:
        return self._total_out


# ── Archetype Sampler (standalone utility) ────────────────────────────────────


def sample_archetype(archetype: str) -> dict:
    """Return one set of sampled behavioral parameters for the given archetype."""
    arch = ARCHETYPES.get(archetype, ARCHETYPES["research"])
    return {k: max(0.05, random.gauss(mean, std)) for k, (mean, std) in arch.items()}
