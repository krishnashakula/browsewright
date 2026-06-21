"""Unit tests for output helpers in notify.py."""

from __future__ import annotations

import json

import aiohttp
import pytest

from browsewright import notify


def test_to_json_file_writes_round_trippable_json(tmp_path) -> None:
    path = tmp_path / "nested" / "result.json"
    data = {"answer": "ok", "tokens": 12}

    written = notify.to_json_file(str(path), data)

    assert written == str(path)
    assert json.loads(path.read_text(encoding="utf-8")) == data


def test_to_console_pretty_prints_json(capsys) -> None:
    notify.to_console("Result", {"answer": "ok", "count": 2})

    captured = capsys.readouterr()
    assert "=== Result ===" in captured.out
    assert '"answer": "ok"' in captured.out
    assert '"count": 2' in captured.out


@pytest.mark.asyncio
async def test_to_slack_returns_true_for_2xx(monkeypatch) -> None:
    class FakeResponse:
        def __init__(self, status: int) -> None:
            self.status = status

        async def __aenter__(self) -> FakeResponse:
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

    class FakeSession:
        async def __aenter__(self) -> FakeSession:
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        def post(self, webhook_url: str, *, json: dict, timeout: aiohttp.ClientTimeout):
            assert webhook_url == "https://example.com/webhook"
            assert json == {"text": "hello"}
            assert timeout.total == 10
            return FakeResponse(204)

    monkeypatch.setattr(notify.aiohttp, "ClientSession", FakeSession)

    assert await notify.to_slack("https://example.com/webhook", "hello") is True


@pytest.mark.asyncio
async def test_to_slack_returns_false_on_client_error(monkeypatch) -> None:
    class FakeSession:
        async def __aenter__(self) -> FakeSession:
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        def post(self, webhook_url: str, *, json: dict, timeout: aiohttp.ClientTimeout):
            raise aiohttp.ClientError("boom")

    monkeypatch.setattr(notify.aiohttp, "ClientSession", FakeSession)

    assert await notify.to_slack("https://example.com/webhook", "hello") is False
