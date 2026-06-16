"""Unit tests for the snapshot diff engine (pure logic, order-insensitive)."""

from __future__ import annotations

from browsewright import snapshot
from browsewright.snapshot import _norm, diff, render_changes


def test_identical_is_no_change() -> None:
    data = {"price": "$20", "plans": ["Free", "Pro"]}
    assert diff(data, dict(data)) == []


def test_list_order_does_not_count_as_change() -> None:
    old = {"tags": ["a", "b", "c"]}
    new = {"tags": ["c", "a", "b"]}
    assert diff(old, new) == []


def test_scalar_modified() -> None:
    changes = diff({"price": "$20"}, {"price": "$24"})
    assert changes == [
        {"field": "price", "kind": "modified", "old": "$20", "new": "$24"}
    ]


def test_scalar_list_add_and_remove() -> None:
    changes = diff({"tags": ["a", "b"]}, {"tags": ["a", "c"]})
    assert {"field": "tags", "kind": "added", "value": "c"} in changes
    assert {"field": "tags", "kind": "removed", "value": "b"} in changes


def test_named_list_matches_by_name_and_diffs_field() -> None:
    old = {"plans": [{"name": "Pro", "price": "$20"}]}
    new = {"plans": [{"name": "Pro", "price": "$24"}]}
    changes = diff(old, new)
    assert changes == [
        {"field": "Pro.price", "kind": "modified", "old": "$20", "new": "$24"}
    ]


def test_named_list_added_plan() -> None:
    old = {"plans": [{"name": "Free"}]}
    new = {"plans": [{"name": "Free"}, {"name": "Enterprise"}]}
    changes = diff(old, new)
    assert {"field": "plans", "kind": "added", "value": "Enterprise"} in changes


def test_norm_strips_underscore_keys() -> None:
    assert _norm({"a": 1, "_meta": "ignore-me"}) == {"a": 1}


def test_underscore_fields_are_ignored_in_diff() -> None:
    # _tokens/_meta-style bookkeeping keys must not trigger false alerts.
    assert diff({"a": 1, "_tokens": 100}, {"a": 1, "_tokens": 999}) == []


def test_render_changes_is_human_readable() -> None:
    lines = render_changes(
        [
            {"field": "price", "kind": "modified", "old": "$20", "new": "$24"},
            {"field": "plans", "kind": "added", "value": "Enterprise"},
            {"field": "plans", "kind": "removed", "value": "Legacy"},
        ]
    )
    assert lines[0] == '~ price: "$20" -> "$24"'
    assert lines[1] == '+ plans: added "Enterprise"'
    assert lines[2] == '- plans: removed "Legacy"'


def test_save_load_roundtrip(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(snapshot, "STATE_DIR", tmp_path)
    assert snapshot.load_snapshot("target-x") is None  # first run
    snapshot.save_snapshot("target-x", {"price": "$9"})
    loaded = snapshot.load_snapshot("target-x")
    assert loaded["data"] == {"price": "$9"}
    assert loaded["name"] == "target-x"
