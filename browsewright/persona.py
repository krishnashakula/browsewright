"""
Browsewright — Persona Management
Identity scaffold, SQLite persistence, per-domain zone reputation seeding.
"""

from __future__ import annotations

import json
import random
import shutil
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import (
    ARCHETYPES,
    DEFAULT_READING_WPM,
    DEFAULT_TYPING_WPM,
    DOMAIN_ARCHETYPE_HINTS,
)

# State lives in the user's home, NOT inside the installed package — packages
# may be read-only or shared. One-time migration copies a legacy in-package DB.
DB_PATH = Path.home() / ".browsewright" / "personas.db"
_LEGACY_DB_PATH = Path(__file__).parent / "personas.db"


def _migrate_legacy_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if _LEGACY_DB_PATH.exists() and not DB_PATH.exists():
        try:
            shutil.copy2(_LEGACY_DB_PATH, DB_PATH)
        except OSError:
            pass


# ── Data classes ─────────────────────────────────────────────────────────────


@dataclass
class Fingerprint:
    """Harvested or generated browser fingerprint."""

    user_agent: str
    platform: str
    screen_w: int
    screen_h: int
    color_depth: int
    timezone: str
    language: str
    webgl_vendor: str
    webgl_renderer: str
    hardware_concurrency: int
    device_memory: int


@dataclass
class DomainRecord:
    domain: str
    visit_count: int = 0
    last_visit_ts: float = 0.0
    recaptcha_score: float = 0.5  # estimated; grows with benign visits
    archetype: str = "research"
    notes: str = ""


@dataclass
class Persona:
    id: str
    name: str
    reading_wpm: int
    typing_wpm: float
    fingerprint: Fingerprint
    created_ts: float = field(default_factory=time.time)
    domain_records: dict[str, DomainRecord] = field(default_factory=dict)

    def archetype_for(self, domain: str) -> str:
        """Return the best-fit behavioral archetype for this domain."""
        domain_lower = domain.lower()
        for kw, arch in DOMAIN_ARCHETYPE_HINTS.items():
            if kw in domain_lower:
                return arch
        rec = self.domain_records.get(domain)
        return rec.archetype if rec else "research"

    def sampled_params(self, archetype: str) -> dict:
        """Sample behavioral parameters from the archetype distribution."""
        arch = ARCHETYPES.get(archetype, ARCHETYPES["research"])
        return {k: max(0.1, random.gauss(mean, std)) for k, (mean, std) in arch.items()}

    def record_visit(self, domain: str, benign: bool = True) -> None:
        rec = self.domain_records.setdefault(domain, DomainRecord(domain=domain))
        rec.visit_count += 1
        rec.last_visit_ts = time.time()
        # Benign visits nudge reCAPTCHA score up (capped at 0.92)
        if benign:
            rec.recaptcha_score = min(0.92, rec.recaptcha_score + 0.04)

    def is_warm_on(self, domain: str, min_visits: int = 3) -> bool:
        rec = self.domain_records.get(domain)
        return rec is not None and rec.visit_count >= min_visits


# ── Fingerprint pool ─────────────────────────────────────────────────────────

_FINGERPRINT_POOL: list[dict] = [
    {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.6367.119 Safari/537.36"
        ),
        "platform": "Win32",
        "screen_w": 1920,
        "screen_h": 1080,
        "color_depth": 24,
        "timezone": "America/New_York",
        "language": "en-US",
        "webgl_vendor": "Google Inc. (NVIDIA)",
        "webgl_renderer": "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0)",
        "hardware_concurrency": 12,
        "device_memory": 8,
    },
    {
        "user_agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/123.0.6312.107 Safari/537.36"
        ),
        "platform": "MacIntel",
        "screen_w": 2560,
        "screen_h": 1600,
        "color_depth": 30,
        "timezone": "America/Los_Angeles",
        "language": "en-US",
        "webgl_vendor": "Apple Inc.",
        "webgl_renderer": "Apple M2 Pro",
        "hardware_concurrency": 10,
        "device_memory": 16,
    },
    {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.6367.78 Safari/537.36 Edg/124.0.0.0"
        ),
        "platform": "Win32",
        "screen_w": 1366,
        "screen_h": 768,
        "color_depth": 24,
        "timezone": "Europe/London",
        "language": "en-GB",
        "webgl_vendor": "Google Inc. (Intel)",
        "webgl_renderer": "ANGLE (Intel, Intel(R) UHD Graphics 620 Direct3D11 vs_5_0 ps_5_0)",
        "hardware_concurrency": 4,
        "device_memory": 4,
    },
    {
        "user_agent": (
            "Mozilla/5.0 (X11; Linux x86_64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.6367.60 Safari/537.36"
        ),
        "platform": "Linux x86_64",
        "screen_w": 2560,
        "screen_h": 1440,
        "color_depth": 24,
        "timezone": "Europe/Berlin",
        "language": "de-DE",
        "webgl_vendor": "AMD",
        "webgl_renderer": "AMD Radeon RX 6800 XT",
        "hardware_concurrency": 16,
        "device_memory": 32,
    },
]


def _random_fingerprint() -> Fingerprint:
    fp = random.choice(_FINGERPRINT_POOL).copy()
    # Inject minor random variation so no two personas share identical values
    fp["screen_w"] += random.choice([0, 0, 0, -2, 2])
    fp["hardware_concurrency"] = max(
        2, fp["hardware_concurrency"] + random.choice([0, 0, 2, -2])
    )
    return Fingerprint(**fp)


# ── Persona Manager ──────────────────────────────────────────────────────────


class PersonaManager:
    def __init__(self, db_path: Path = DB_PATH):
        if db_path == DB_PATH:
            _migrate_legacy_db()
        self.db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS personas (
                    id TEXT PRIMARY KEY,
                    name TEXT,
                    reading_wpm INTEGER,
                    typing_wpm REAL,
                    fingerprint_json TEXT,
                    created_ts REAL,
                    domain_records_json TEXT
                )
            """)
            con.commit()

    def get_or_create(self, persona_id: str | None = None) -> Persona:
        if persona_id:
            p = self._load(persona_id)
            if p:
                return p
        return self._create()

    def _create(self) -> Persona:
        adj = random.choice(["Swift", "Quiet", "Bright", "Calm", "Bold"])
        noun = random.choice(["Sparrow", "River", "Stone", "Cloud", "Ember"])
        p = Persona(
            id=str(uuid.uuid4()),
            name=f"{adj}{noun}",
            reading_wpm=int(random.gauss(DEFAULT_READING_WPM, 30)),
            typing_wpm=max(20, random.gauss(DEFAULT_TYPING_WPM, 8)),
            fingerprint=_random_fingerprint(),
        )
        self._save(p)
        print(f"[persona] Created '{p.name}' ({p.id[:8]})")
        return p

    def _save(self, p: Persona) -> None:
        with sqlite3.connect(self.db_path) as con:
            con.execute(
                """INSERT OR REPLACE INTO personas
                   VALUES (?,?,?,?,?,?,?)""",
                (
                    p.id,
                    p.name,
                    p.reading_wpm,
                    p.typing_wpm,
                    json.dumps(asdict(p.fingerprint)),
                    p.created_ts,
                    json.dumps({d: asdict(r) for d, r in p.domain_records.items()}),
                ),
            )
            con.commit()

    def _load(self, persona_id: str) -> Persona | None:
        with sqlite3.connect(self.db_path) as con:
            row = con.execute(
                "SELECT * FROM personas WHERE id=?", (persona_id,)
            ).fetchone()
        if not row:
            return None

        pid, name, rwpm, twpm, fp_json, cts, dr_json = row
        fp_data = json.loads(fp_json)
        dr_data = json.loads(dr_json) if dr_json else {}

        p = Persona(
            id=pid,
            name=name,
            reading_wpm=rwpm,
            typing_wpm=twpm,
            fingerprint=Fingerprint(**fp_data),
            created_ts=cts,
            domain_records={d: DomainRecord(**v) for d, v in dr_data.items()},
        )
        print(
            f"[persona] Loaded '{p.name}' ({p.id[:8]}), "
            f"domains known: {len(p.domain_records)}"
        )
        return p

    def save(self, p: Persona) -> None:
        """Public save — call after any mutation."""
        self._save(p)

    def list_personas(self) -> list[dict]:
        with sqlite3.connect(self.db_path) as con:
            rows = con.execute("SELECT id, name, created_ts FROM personas").fetchall()
        return [{"id": r[0], "name": r[1], "created": r[2]} for r in rows]
