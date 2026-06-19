"""Smoke tests: the package imports and its public API is intact (no key needed)."""

from __future__ import annotations

import importlib
import sys

import pytest

import browsewright


def test_version_is_semver_string() -> None:
    assert isinstance(browsewright.__version__, str)
    assert browsewright.__version__.count(".") >= 2


def test_public_api_is_exported() -> None:
    expected = {
        "search",
        "SearchResult",
        "fetch_text",
        "extract_structured",
        "competitor_watch",
        "track_price",
        "enrich_lead",
        "brand_monitor",
        "fill_form",
    }
    missing = expected - set(browsewright.__all__)
    assert not missing, f"missing from __all__: {missing}"
    for name in expected:
        assert hasattr(browsewright, name), f"browsewright.{name} not importable"


def test_entry_point_modules_import() -> None:
    # CLI / tasks / MCP server must import without an API key or a browser.
    for mod in (
        "browsewright.cli",
        "browsewright.tasks_cli",
        "browsewright.server",
    ):
        importlib.import_module(mod)


def test_bw_version_flag_prints_and_exits(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    cli = importlib.import_module("browsewright.cli")
    monkeypatch.setattr(sys, "argv", ["bw", "--version"])

    with pytest.raises(SystemExit) as exc:
        cli.main()

    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"browsewright {browsewright.__version__}"
