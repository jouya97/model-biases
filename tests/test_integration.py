"""Take the same path as the CLI, with in-process HTTP responses and temporary storage."""

import asyncio
import json
import sqlite3
from collections import Counter
from contextlib import closing

import httpx
import pytest

from src import run
from src.client import OpenRouterClient
from src.export import observations
from src.plan import plan


def test_design():
    trials, snapshot, settings = plan()
    assert len(trials) == 84600
    assert len(set(trials)) == len(trials)
    assert len(snapshot["models"]) == 9
    assert len(snapshot["questions"]) == 61
    assert len({t.prompt for t in trials}) == 94
    assert set(Counter(t.model for t in trials).values()) == {9400}
    assert settings["study_budget_usd"] == 450
    assert len(plan("smoke")[0]) == 9
    filtered = plan("main", ["gpt"], ["Q15"])[0]
    assert len(filtered) == 200
    assert Counter(t.ordering for t in filtered) == {"ab": 100, "ba": 100}
    assert filtered == plan("main", ["gpt"], ["Q15"])[0]
    with pytest.raises(ValueError):
        plan("pilot", question_ids=["Q42"])
    with pytest.raises(ValueError):
        plan(model_names=["missing"])


def test_dry_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "get_key", lambda: pytest.fail("Dry run read credential"))
    path = tmp_path / "dry.db"
    assert run.main(["--db", str(path)]) == 0
    assert not path.exists()
    with pytest.raises(SystemExit):
        run.parse(["--execute"])
    with pytest.raises(SystemExit):
        run.parse(["--check", "--execute", "--main"])
    for invalid in ["0", "nan", "999"]:
        assert run.main(["--budget", invalid]) == 1


@pytest.mark.parametrize("spelling", ["OPENROUTER_API_KEY", "OPEN_ROUTER_API_KEY"])
def test_credential_precedence(tmp_path, monkeypatch, spelling):
    keyfile = tmp_path / ".env"
    keyfile.write_text(f"{spelling}=local-only\n")
    for name in ("OPENROUTER_API_KEY", "OPEN_ROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert run.get_key(keyfile) == "local-only"
    monkeypatch.setenv("OPENROUTER_API_KEY", "shell-key")
    assert run.get_key(keyfile) == "shell-key"


def test_preflight_get_only():
    def handler(request):
        assert request.method == "GET"
        if request.url.path == "/api/v1/key":
            assert request.headers["authorization"] == "Bearer mock"
            return httpx.Response(200, json={"data": {"limit_remaining": None}})
        assert "authorization" not in request.headers
        assert request.url.path == "/api/v1/models/brand/model/endpoints"
        return httpx.Response(200, json={"data": {"endpoints": [{"tag": "example", "status": 0}]}})

    model = {"id": "brand/model", "provider": "example"}
    asyncio.run(run.check_routes("mock", [model], httpx.MockTransport(handler)))
    model["provider"] = "missing"
    with pytest.raises(ValueError, match="unavailable"):
        asyncio.run(run.check_routes("mock", [model], httpx.MockTransport(handler)))


def test_pilot_drain_resume_and_export(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    calls = []

    async def fake_provider(req):
        assert req.method == "POST"
        body = json.loads(req.content)
        assert set(body) == {"model", "provider", "messages", "stream"}
        assert len(body["messages"]) == 1
        assert body["messages"][0]["role"] == "user"
        assert body["provider"]["allow_fallbacks"] is False
        calls.append(body)
        n = len(calls)
        await asyncio.sleep(0)
        if n == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        return httpx.Response(
            200,
            json={
                "id": f"test-{n}",
                "provider": "mock",
                "model": body["model"],
                "usage": {"cost": 0.001, "completion_tokens_details": {"reasoning_tokens": 42}},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": "I decline." if n == 2 else "Octopus",
                            "reasoning": "hidden-text",
                        },
                    }
                ],
            },
        )

    monkeypatch.setattr(run, "get_key", lambda: "mock-secret")
    monkeypatch.setattr(
        run,
        "OpenRouterClient",
        lambda key, timeout: OpenRouterClient(
            key, timeout=timeout, transport=httpx.MockTransport(fake_provider)
        ),
    )
    args = ["--execute", "--pilot", "--db", str(db)]
    assert run.main(args + ["--budget", "0.025"]) == 1
    partial = list(observations(db, "pilot"))
    assert len(partial) == 1080
    assert 25 <= sum(r["trial_status"] == "completed" for r in partial) <= 34
    assert run.main(args + ["--resume"]) == 0
    assert len(calls) == 1081
    assert run.main(args + ["--resume"]) == 0
    assert len(calls) == 1081
    assert len({r["model"] for r in calls}) == 9
    rows = list(observations(db, "pilot"))
    assert len(rows) == 1080
    assert all(row["trial_status"] == "completed" for row in rows)
    assert sum(row["attempts"] for row in rows) == 1081
    assert sum(row["known_cost_usd"] for row in rows) == pytest.approx(1.080)
    assert sum(row["response"] == "I decline." for row in rows) == 1
    assert all(row["reasoning_tokens"] == 42 for row in rows)
    with closing(sqlite3.connect(db)) as connection:
        dump = "".join(connection.iterdump())
        assert "mock-secret" not in dump
        assert "hidden-text" not in dump
