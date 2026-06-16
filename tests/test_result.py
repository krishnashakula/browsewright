"""Unit tests for the SearchResult dataclass (pure, no browser/API needed)."""

from __future__ import annotations

from browsewright.result import SearchResult


def test_tokens_total_is_sum() -> None:
    r = SearchResult(answer="x", url="u", goal="g", tokens_in=100, tokens_out=23)
    assert r.tokens_total == 123


def test_defaults() -> None:
    r = SearchResult(answer="", url="u", goal="g")
    assert r.success is False
    assert r.stage == ""
    assert r.vendor == "none"
    assert r.tokens_total == 0
    assert r.elapsed_s == 0.0


def test_to_dict_drops_log_and_adds_tokens_total() -> None:
    r = SearchResult(
        answer="hello",
        url="https://example.com",
        goal="what is this",
        success=True,
        stage="api",
        tokens_in=10,
        tokens_out=5,
        log="lots of verbose noise",
    )
    d = r.to_dict()
    assert "log" not in d
    assert d["tokens_total"] == 15
    assert d["answer"] == "hello"
    assert d["stage"] == "api"
    assert d["success"] is True


def test_str_returns_answer() -> None:
    r = SearchResult(answer="the answer", url="u", goal="g")
    assert str(r) == "the answer"
