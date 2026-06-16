"""
Browsewright — snapshot store + granular diff for change monitoring (Tasks 1 & 4).

Persists the last structured extraction per watch target and computes what
changed since the previous run, in plain terms:

  - lists are compared order-insensitively, so the LLM returning the same
    items in a different order does NOT raise a false "changed" alert;
  - lists of named objects (e.g. pricing plans) are matched by name, so a
    changed price reads as "Pro.price: $20 -> $24", not "the whole list changed".

Snapshots live under ~/.browsewright/snapshots/.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

STATE_DIR = Path.home() / ".browsewright" / "snapshots"

# Keys we treat as the identity of an object inside a list (plans, products…).
_NAME_KEYS = ("name", "title", "plan", "id", "sku", "label", "product_name")


def _path_for(name: str) -> Path:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:16]
    return STATE_DIR / f"{digest}.json"


def load_snapshot(name: str) -> dict | None:
    """Return the previously saved data for `name`, or None on first run."""
    p = _path_for(name)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def save_snapshot(name: str, data: dict) -> None:
    payload = {"saved_ts": time.time(), "name": name, "data": data}
    _path_for(name).write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )


# ── Normalization (order-insensitive comparison) ──────────────────────────────


def _norm(v: Any) -> Any:
    """Canonical form so equality ignores list order and metadata keys."""
    if isinstance(v, list):
        items = [_norm(x) for x in v]
        try:
            return sorted(
                items, key=lambda x: json.dumps(x, sort_keys=True, default=str)
            )
        except TypeError:
            return items
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items() if not str(k).startswith("_")}
    return v


def _scalar(x: Any) -> str:
    if isinstance(x, (str, int, float, bool)):
        return str(x)
    return json.dumps(x, sort_keys=True, default=str)


def _key_of(item: Any) -> str | None:
    if isinstance(item, dict):
        for k in _NAME_KEYS:
            if item.get(k):
                return str(item[k])
    return None


def _diff_named_list(field: str, old_list: list, new_list: list) -> list[dict]:
    """Match objects by name and diff field-by-field."""
    out: list[dict] = []
    old_map = {_key_of(x): x for x in old_list if _key_of(x)}
    new_map = {_key_of(x): x for x in new_list if _key_of(x)}

    for name in new_map:
        if name not in old_map:
            out.append({"field": field, "kind": "added", "value": name})
    for name in old_map:
        if name not in new_map:
            out.append({"field": field, "kind": "removed", "value": name})
    for name in old_map:
        if name in new_map and _norm(old_map[name]) != _norm(new_map[name]):
            oi, ni = old_map[name], new_map[name]
            for k in sorted(
                k for k in (set(oi) | set(ni)) if not str(k).startswith("_")
            ):
                if _norm(oi.get(k)) != _norm(ni.get(k)):
                    out.append(
                        {
                            "field": f"{name}.{k}",
                            "kind": "modified",
                            "old": oi.get(k),
                            "new": ni.get(k),
                        }
                    )
    return out


def diff(old: dict, new: dict) -> list[dict]:
    """Return a list of granular, order-insensitive change records.
    Each record is one of:
      {"field", "kind": "modified", "old", "new"}
      {"field", "kind": "added"|"removed", "value"}
    """
    changes: list[dict] = []
    fields = sorted(k for k in (set(old) | set(new)) if not str(k).startswith("_"))
    for field in fields:
        o, n = old.get(field), new.get(field)
        if _norm(o) == _norm(n):
            continue
        if (
            isinstance(o, list)
            and isinstance(n, list)
            and (any(_key_of(x) for x in o) or any(_key_of(x) for x in n))
        ):
            changes.extend(_diff_named_list(field, o or [], n or []))
        elif isinstance(o, list) and isinstance(n, list):
            so, sn = set(map(_scalar, o)), set(map(_scalar, n))
            for added in sorted(sn - so):
                changes.append({"field": field, "kind": "added", "value": added})
            for removed in sorted(so - sn):
                changes.append({"field": field, "kind": "removed", "value": removed})
        else:
            changes.append({"field": field, "kind": "modified", "old": o, "new": n})
    return changes


def render_changes(changes: list[dict]) -> list[str]:
    """Plain-English one-liner per change, for humans and Slack."""
    lines = []
    for c in changes:
        field = c["field"]
        if c["kind"] == "added":
            lines.append(f'+ {field}: added "{c.get("value")}"')
        elif c["kind"] == "removed":
            lines.append(f'- {field}: removed "{c.get("value")}"')
        else:
            lines.append(f'~ {field}: "{c.get("old")}" -> "{c.get("new")}"')
    return lines
