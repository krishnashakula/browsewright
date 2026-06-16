"""
Browsewright — Browser Layer (Layer 0 + System 1 Motor)

Layer 0: nodriver wrapping real Chrome with native TLS — no fingerprint spoofing.
System 1: Fast local motor layer — Bézier mouse, Gaussian tremor, human typing,
          content-density-aware scroll. Zero LLM calls, <50 ms per action.
"""

from __future__ import annotations

import asyncio
import pathlib
import random
import re

try:
    import nodriver as uc
except ImportError:
    uc = None  # type: ignore

from .config import ERROR_RATE
from .persona import Persona

# ── Bézier + Tremor helpers ───────────────────────────────────────────────────


def _bezier_points(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    steps: int = 30,
) -> list[tuple[float, float]]:
    """Cubic Bézier curve between two screen points with random control points."""
    cx1 = x0 + random.uniform(0.1, 0.4) * (x1 - x0) + random.gauss(0, 12)
    cy1 = y0 + random.uniform(0.1, 0.4) * (y1 - y0) + random.gauss(0, 12)
    cx2 = x0 + random.uniform(0.6, 0.9) * (x1 - x0) + random.gauss(0, 12)
    cy2 = y0 + random.uniform(0.6, 0.9) * (y1 - y0) + random.gauss(0, 12)

    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        px = u**3 * x0 + 3 * u**2 * t * cx1 + 3 * u * t**2 * cx2 + t**3 * x1
        py = u**3 * y0 + 3 * u**2 * t * cy1 + 3 * u * t**2 * cy2 + t**3 * y1
        # Micro-tremor (Murata & Iwase 2001 model — Gaussian noise on position)
        px += random.gauss(0, 0.6)
        py += random.gauss(0, 0.6)
        pts.append((px, py))
    return pts


def _typing_delay(wpm: float) -> float:
    """Inter-keystroke delay in seconds, with ±20 % jitter."""
    base = 60.0 / (wpm * 5)  # avg chars-per-second at given WPM
    return max(0.03, random.gauss(base, base * 0.2))


def _word_count(html: str) -> int:
    """Rough word count from HTML snippet."""
    text = re.sub(r"<[^>]+>", " ", html)
    return len(text.split())


# ── Scene Graph ───────────────────────────────────────────────────────────────


class SceneElement:
    """A single interactive DOM element captured in the scene graph."""

    __slots__ = ("tag", "text", "x", "y", "w", "h", "elem_id")

    def __init__(
        self,
        tag: str,
        text: str,
        x: float,
        y: float,
        w: float,
        h: float,
        elem_id: str = "",
    ):
        self.tag = tag
        self.text = text
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.elem_id = elem_id

    @property
    def center(self) -> tuple[float, float]:
        """Return center (cx, cy) of the element's bounding box."""
        return self.x + self.w / 2, self.y + self.h / 2


class SceneGraph:
    """Lightweight snapshot of a page's interactive elements and metadata."""

    def __init__(
        self,
        elements: list[SceneElement],
        screenshot_b64: str,
        word_count: int,
        image_count: int,
        page_text: str = "",
    ):
        self.elements = elements
        self.screenshot_b64 = screenshot_b64
        self.word_count = word_count
        self.image_count = image_count
        self.page_text = page_text  # first ~2000 chars of visible text for LLM context

    def find(self, query: str) -> list[SceneElement]:
        """Return elements whose text or tag contains query (case-insensitive)."""
        q = query.lower()
        return [e for e in self.elements if q in e.text.lower() or q in e.tag.lower()]


# ── Browser Session ───────────────────────────────────────────────────────────


class BrowserSession:
    """Wraps a nodriver Chrome instance with human-like motor behaviors."""

    def __init__(
        self,
        persona: Persona,
        vendor: str,
        immune,
        origin_ip: str | None = None,
        headless: bool = True,
    ):
        self.persona = persona
        self.vendor = vendor
        self.immune = immune
        self.origin_ip = origin_ip
        self.headless = headless
        self._browser = None
        self._tab = None
        self._cur_x: float = 400
        self._cur_y: float = 300

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Launch Chrome with a persistent per-persona profile directory."""
        if uc is None:
            raise RuntimeError("nodriver not installed. Run: pip install nodriver")

        # Persist Chrome profile so cookies/history survive across runs.
        # Amazon and similar sites trust returning profiles far more than fresh ones.
        profile_dir = (
            pathlib.Path.home() / ".browsewright" / "profiles" / self.persona.id
        )
        profile_dir.mkdir(parents=True, exist_ok=True)

        fp = self.persona.fingerprint
        args = [
            f"--window-size={fp.screen_w},{fp.screen_h}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        # nodriver's headless= kwarg is unreliable across versions (a window
        # still appears). Add the Chrome flag explicitly so headless actually
        # hides the window. --headless=new is the modern, stealthier mode.
        if self.headless:
            args.append("--headless=new")
            args.append("--disable-gpu")

        self._browser = await uc.start(headless=self.headless, browser_args=args)
        self._tab = await self._browser.get("about:blank")
        await self._inject_fingerprint()

    async def stop(self) -> None:
        """Close the browser."""
        if self._browser:
            self._browser.stop()

    async def navigate(self, url: str) -> None:
        """Navigate and wait for page to stabilise."""
        assert self._tab is not None
        # tab.get() already waits for DOMContentLoaded internally.
        # We add a flat sleep on top to allow React/JS hydration to finish.
        # Polling evaluate() during load can corrupt the CDP session, so we avoid it.
        await self._tab.get(url)
        await asyncio.sleep(random.uniform(4.0, 6.0))

    async def get_html(self) -> str:
        """Return the page's visible text (body.innerText) — no markup, no <head>."""
        assert self._tab is not None
        # Try evaluate() first; fall back to get_content() if it returns nothing
        try:
            raw = await self._tab.evaluate(
                "document.body ? document.body.innerText.slice(0, 12000) : ''"
            )
            if raw:
                return str(raw)
        except Exception as exc:
            print(f"[browser] get_html evaluate failed: {exc}")
        # Fallback: strip tags from raw HTML via get_content()
        try:
            html = await self._tab.get_content()
            if html:
                text = re.sub(r"<[^>]+>", " ", html)
                text = re.sub(r"\s+", " ", text).strip()
                return text[:12000]
        except Exception as exc:
            print(f"[browser] get_html get_content fallback failed: {exc}")
        return ""

    # ── Fingerprint injection ─────────────────────────────────────────────────

    async def _inject_fingerprint(self) -> None:
        """Inject stealth overrides that run BEFORE every page script via CDP."""
        assert self._tab is not None
        assert uc is not None
        fp = self.persona.fingerprint
        hc = fp.hardware_concurrency
        # addScriptToEvaluateOnNewDocument runs before any page JS — critical for
        # defeating navigator.webdriver checks that fire on document creation.
        js = (
            "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});\n"
            "delete navigator.__proto__.webdriver;\n"
            f"Object.defineProperty(navigator,'platform',"
            f"{{get:()=>'{fp.platform}'}});\n"
            f"Object.defineProperty(navigator,'hardwareConcurrency',"
            f"{{get:()=>{hc}}});\n"
            f"Object.defineProperty(navigator,'deviceMemory',"
            f"{{get:()=>{fp.device_memory}}});\n"
            f"Object.defineProperty(navigator,'language',"
            f"{{get:()=>'{fp.language}'}});\n"
            f"Object.defineProperty(navigator,'languages',"
            f"{{get:()=>['{fp.language}','en']}});\n"
            f"Object.defineProperty(screen,'width',{{get:()=>{fp.screen_w}}});\n"
            f"Object.defineProperty(screen,'height',{{get:()=>{fp.screen_h}}});\n"
            f"Object.defineProperty(screen,'colorDepth',"
            f"{{get:()=>{fp.color_depth}}});\n"
        )
        await self._tab.send(
            uc.cdp.page.add_script_to_evaluate_on_new_document(source=js)
        )

    # ── System 1: Motor Layer ─────────────────────────────────────────────────

    async def mouse_move(self, x: float, y: float) -> None:
        """Move mouse along a Bézier curve with micro-tremor."""
        assert self._tab is not None
        assert uc is not None
        pts = _bezier_points(self._cur_x, self._cur_y, x, y, steps=25)
        for px, py in pts:
            await self._tab.send(
                uc.cdp.input_.dispatch_mouse_event(type_="mouseMoved", x=px, y=py)
            )
            await asyncio.sleep(random.uniform(0.005, 0.015))
        self._cur_x, self._cur_y = x, y

    async def click(self, x: float, y: float) -> None:
        """Human-accurate click with pre-hover and slight position jitter."""
        assert self._tab is not None
        assert uc is not None
        jx = x + random.gauss(0, 1.5)
        jy = y + random.gauss(0, 1.5)
        await self.mouse_move(jx, jy)
        await asyncio.sleep(random.uniform(0.06, 0.18))

        for event_type in ("mousePressed", "mouseReleased"):
            await self._tab.send(
                uc.cdp.input_.dispatch_mouse_event(
                    type_=event_type,
                    x=jx,
                    y=jy,
                    button="left",  # type: ignore[arg-type]
                    click_count=1,
                )
            )
            await asyncio.sleep(random.uniform(0.04, 0.10))

    async def type_text(self, text: str) -> None:
        """Type with per-persona WPM, realistic errors, and correction."""
        assert self._tab is not None
        assert uc is not None
        wpm = self.persona.typing_wpm

        for char in text:
            if random.random() < ERROR_RATE:
                wrong = random.choice("qwertyuiopasdfghjklzxcvbnm")
                await self._send_key(wrong)
                await asyncio.sleep(_typing_delay(wpm) * 1.2)
                await self._tab.send(
                    uc.cdp.input_.dispatch_key_event(
                        type_="keyDown",
                        key="Backspace",
                        code="Backspace",
                        windows_virtual_key_code=8,
                    )
                )
                await asyncio.sleep(_typing_delay(wpm) * 0.8)

            await self._send_key(char)
            await asyncio.sleep(_typing_delay(wpm))

    async def _send_key(self, char: str) -> None:
        assert self._tab is not None
        assert uc is not None
        for ev in ("keyDown", "keyUp"):
            await self._tab.send(
                uc.cdp.input_.dispatch_key_event(
                    type_=ev,
                    text=char if ev == "keyDown" else "",
                    key=char,
                    code=f"Key{char.upper()}",
                )
            )

    async def scroll(self, pixels: int, velocity_px_s: float) -> None:
        """Scroll `pixels` at `velocity_px_s` in natural chunks."""
        assert self._tab is not None
        assert uc is not None
        chunk = 120
        delay = chunk / max(velocity_px_s, 1)
        direction = 1 if pixels > 0 else -1
        remaining = abs(pixels)

        while remaining > 0:
            amt = min(chunk, remaining) * direction
            await self._tab.send(
                uc.cdp.input_.dispatch_mouse_event(
                    type_="mouseWheel",
                    x=self._cur_x,
                    y=self._cur_y,
                    delta_x=0.0,
                    delta_y=float(amt),
                )
            )
            remaining -= chunk
            jitter = random.gauss(delay, delay * 0.15)
            await asyncio.sleep(max(0.02, jitter))

    # ── Scene Graph Builder ───────────────────────────────────────────────────

    async def build_scene_graph(self) -> SceneGraph:
        """Screenshot + lightweight DOM scan -> SceneGraph."""
        assert self._tab is not None
        assert uc is not None

        # Screenshot — retry up to 3 times; log failure reason for debugging
        b64 = ""
        for _attempt in range(3):
            try:
                ss = await self._tab.send(uc.cdp.page.capture_screenshot(format_="png"))
                b64 = ss.data if hasattr(ss, "data") else ""
                if b64:
                    break
                print(f"[browser] screenshot attempt {_attempt + 1}: empty data")
            except Exception as exc:
                print(f"[browser] screenshot attempt {_attempt + 1} failed: {exc}")
            await asyncio.sleep(1.0)

        js = """
        (() => {
            const tags = ['a','button','input','select','textarea',
                          '[role="button"]','[onclick]'];
            const els = [];
            document.querySelectorAll(tags.join(',')).forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.top >= 0) {
                    els.push({
                        tag:  el.tagName.toLowerCase(),
                        text: (el.innerText || el.value || el.placeholder
                               || el.ariaLabel || '').slice(0, 80),
                        x: r.left, y: r.top, w: r.width, h: r.height,
                        id: el.id || ''
                    });
                }
            });
            const imgs  = document.querySelectorAll('img').length;
            const body  = document.body.innerText || '';
            const words = body.split(/\\s+/).filter(Boolean).length;
            return {
                elements: els.slice(0, 120),
                images: imgs,
                words: words,
                text: body.slice(0, 2000)
            };
        })()
        """
        raw = await self._tab.evaluate(js)

        elements: list[SceneElement] = []
        img_count = 0
        word_count = 0
        page_text = ""

        if isinstance(raw, dict):
            img_count = raw.get("images", 0)
            word_count = raw.get("words", 0)
            page_text = raw.get("text", "")
            for e in raw.get("elements", []):
                elements.append(
                    SceneElement(
                        tag=e.get("tag", ""),
                        text=e.get("text", ""),
                        x=e.get("x", 0),
                        y=e.get("y", 0),
                        w=e.get("w", 0),
                        h=e.get("h", 0),
                        elem_id=e.get("id", ""),
                    )
                )

        return SceneGraph(elements, b64, word_count, img_count, page_text)

    # ── Convenience ───────────────────────────────────────────────────────────

    async def click_element(self, el: SceneElement) -> None:
        """Click an element by its center coordinates."""
        cx, cy = el.center
        await self.click(cx, cy)

    async def screenshot_b64(self) -> str:
        """Capture a base64-encoded PNG screenshot."""
        assert self._tab is not None
        assert uc is not None
        ss = await self._tab.send(uc.cdp.page.capture_screenshot(format_="png"))
        return ss.data if hasattr(ss, "data") else ""

    async def get_current_url(self) -> str:
        """Return the browser's current URL as a plain str."""
        if self._tab is None:
            return ""
        raw = await self._tab.evaluate("location.href")
        return str(raw) if raw else ""

    async def go_back(self) -> None:
        """Navigate back in browser history."""
        if self._tab is not None:
            await self._tab.evaluate("history.back()")

    async def click_text_anywhere(self, text: str) -> None:
        """JS fallback: find any element whose visible text matches and click it."""
        assert self._tab is not None
        escaped = text.replace("'", "\\'")
        js = f"""
        (() => {{
            const needle = '{escaped}'.toLowerCase();
            const all = document.querySelectorAll('a,button,[role="button"],input[type="submit"]');
            for (const el of all) {{
                if ((el.innerText || el.value || '').toLowerCase().includes(needle)) {{
                    el.scrollIntoView();
                    el.click();
                    return true;
                }}
            }}
            return false;
        }})()
        """
        result = await self._tab.evaluate(js)
        print(f"[browser] click_text_anywhere('{text}'): {'hit' if result else 'miss'}")

    # ── Form automation (JS-based; works when screenshots/scene-graph fail) ────

    async def autofill_form(self) -> list[str]:
        """Fill a form the way a human searching would: the FEWEST fields needed.

        Filling every field with random data breaks real forms -- contradictory
        date ranges, exact-date + range together, names in date boxes -- which
        triggers server-side validation errors. So we fill only name fields
        (last/first); if there are none, we fill just the first text input. Date
        fields, ID/number fields, and dropdowns are left at their defaults.

        Pure JS (querySelector + value + input/change events) so it works even
        when the CDP screenshot and scene-graph come back blind (ASP.NET, etc.).
        Returns a list of 'field=value' strings actually filled."""
        assert self._tab is not None
        # Plain (non-f) string: no Python interpolation, so no brace escaping.
        js = r"""
        (() => {
            const surnames = ['Smith','Johnson','Williams','Brown','Jones',
                              'Miller','Davis','Garcia','Wilson','Moore'];
            const firsts   = ['James','Mary','John','Patricia','Robert',
                              'Jennifer','Michael','Linda','David','Susan'];
            const pick = a => a[Math.floor(Math.random()*a.length)];
            const isVisible = el => el.offsetParent !== null
                && !el.disabled && !el.readOnly;

            const texts = Array.from(document.querySelectorAll(
                'input[type=text],input[type=search],input:not([type]),textarea'
            )).filter(isVisible);

            // Field labels often live OUTSIDE the input (a <label for=>, the
            // previous cell in a table row, or a wrapping <label>). Read them so
            // we recognize "Last Name" even when the id is just "txtLN".
            const labelOf = el => {
                let t = '';
                if (el.id) {
                    try {
                        const l = document.querySelector('label[for="'+CSS.escape(el.id)+'"]');
                        if (l) t += ' ' + l.innerText;
                    } catch (e) {}
                }
                const td = el.closest('td');
                if (td && td.previousElementSibling)
                    t += ' ' + td.previousElementSibling.innerText;
                const pl = el.closest('label');
                if (pl) t += ' ' + pl.innerText;
                return t;
            };

            const hintOf = el => ((el.name||'')+' '+(el.id||'')+' '
                + (el.placeholder||'')+' '+(el.ariaLabel||'')+' '+labelOf(el)).toLowerCase();

            // Fill ONE field only -- the single most useful search criterion.
            // Over-constraining (name + first + middle, date ranges, etc.)
            // returns zero matches or trips server validation. A lone surname
            // returns real records. Priority: last name > first name > 1st text.
            const isDate = h => /date|dob|dod|\bdof\b|filing/.test(h);
            const usable = texts.filter(el => !isDate(hintOf(el)));
            const findBy = re => usable.find(el => re.test(hintOf(el)));

            const lastEl  = findBy(/last|lname|surname/);
            const firstEl = findBy(/first|fname|given/);
            const target  = lastEl || firstEl || (usable.length ? usable[0] : null);

            const filled = [];
            if (target) {
                const v = (target === firstEl) ? pick(firsts) : pick(surnames);
                target.focus();
                target.value = v;
                target.dispatchEvent(new Event('input',  {bubbles:true}));
                target.dispatchEvent(new Event('change', {bubbles:true}));
                filled.push((target.name||target.id||'input')+'='+v);
            }
            // Return newline-joined string: nodriver round-trips strings cleanly
            // but deserializes arrays-of-objects unreliably.
            return filled.join('\n');
        })()
        """
        raw = await self._tab.evaluate(js)
        filled = [line for line in str(raw).split("\n") if line] if raw else []
        print(f"[browser] autofill_form: filled {len(filled)} fields")
        return filled

    async def submit_form(self) -> str:
        """Click the most likely search/submit control. Falls back to clicking
        the first submit input, then to form.submit(). Returns what it clicked."""
        assert self._tab is not None
        js = r"""
        (() => {
            const kw = ['search','submit','find','go','lookup','query'];
            const score = el => {
                const t = ((el.value||'')+' '+(el.innerText||'')+' '
                         +(el.id||'')+' '+(el.name||'')).toLowerCase();
                return kw.some(k => t.includes(k)) ? t.trim().slice(0,40) : null;
            };
            // Prefer an explicit submit/button whose label matches a keyword.
            const ctrls = document.querySelectorAll(
                'input[type=submit],button,input[type=button],[role=button]'
            );
            for (const el of ctrls) {
                if (el.offsetParent === null || el.disabled) continue;
                const s = score(el);
                if (s) { el.scrollIntoView(); el.click(); return s; }
            }
            // Fallback: first visible submit input.
            for (const el of document.querySelectorAll('input[type=submit]')) {
                if (el.offsetParent !== null && !el.disabled) {
                    el.click(); return (el.value||'submit').slice(0,40);
                }
            }
            // Last resort: submit the first form directly.
            const f = document.querySelector('form');
            if (f) { f.submit(); return 'form.submit()'; }
            return '';
        })()
        """
        clicked = await self._tab.evaluate(js)
        clicked = str(clicked) if clicked else ""
        print(f"[browser] submit_form: clicked '{clicked or '(nothing found)'}'")
        return clicked

    async def describe_form(self) -> list[dict]:
        """Enumerate the page's fillable fields with their human label, type,
        and (for selects) options. Lets an LLM map a profile onto the form
        instead of dumping random data. Returns [{key,type,label,options?}]."""
        assert self._tab is not None
        js = r"""
        (() => {
            const isVisible = el => el.offsetParent !== null && !el.disabled;
            const labelOf = el => {
                let t = '';
                if (el.id) {
                    try {
                        const l = document.querySelector('label[for="'+CSS.escape(el.id)+'"]');
                        if (l) t += ' ' + l.innerText;
                    } catch (e) {}
                }
                const td = el.closest('td');
                if (td && td.previousElementSibling)
                    t += ' ' + td.previousElementSibling.innerText;
                const pl = el.closest('label');
                if (pl) t += ' ' + pl.innerText;
                return t.replace(/\s+/g,' ').trim().slice(0,100);
            };
            const skip = ['hidden','submit','button','image','reset','file'];
            const out = [];
            document.querySelectorAll('input,select,textarea').forEach(el => {
                const type = (el.type || el.tagName).toLowerCase();
                if (skip.includes(type) || !isVisible(el)) return;
                const key = el.id || el.name;
                if (!key) return;
                const o = {key: key, type: type, label: labelOf(el)};
                if (el.tagName.toLowerCase() === 'select')
                    o.options = Array.from(el.options)
                        .map(x => x.value).filter(Boolean).slice(0, 40);
                out.push(o);
            });
            return JSON.stringify(out);
        })()
        """
        raw = await self._tab.evaluate(js)
        try:
            import json as _json

            fields = _json.loads(raw) if raw else []
        except (ValueError, TypeError):
            fields = []
        print(f"[browser] describe_form: {len(fields)} field(s)")
        return fields

    async def set_fields(self, mapping: dict) -> list[str]:
        """Set form fields from a {field_key: value} mapping (by id or name).
        Fires input/change events so framework-bound forms register the value.
        Returns the keys that were actually set."""
        assert self._tab is not None
        import json as _json

        # Embed the mapping as a JSON literal so values are escaped safely.
        mapping_literal = _json.dumps({str(k): str(v) for k, v in mapping.items()})
        js = (
            "(() => { const m = " + mapping_literal + "; const done = [];"
            "for (const k in m) {"
            "  let el = document.getElementById(k) "
            "        || document.querySelector('[name=\"'+k+'\"]');"
            "  if (!el || m[k] === '') continue;"
            "  el.focus(); el.value = m[k];"
            "  el.dispatchEvent(new Event('input',  {bubbles:true}));"
            "  el.dispatchEvent(new Event('change', {bubbles:true}));"
            "  done.push(k);"
            "} return done.join('\\n'); })()"
        )
        raw = await self._tab.evaluate(js)
        keys = [k for k in str(raw).split("\n") if k] if raw else []
        print(f"[browser] set_fields: set {len(keys)} field(s)")
        return keys
