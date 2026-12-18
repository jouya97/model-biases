import asyncio
import json
import time
from dataclasses import asdict

import httpx
import pytest

from src.client import OpenRouterClient, build_payload

KEY = "never-log-this-test-key"
ARGS = {"model": "example/model", "provider": "example/fp8", "prompt": "Pick one."}


def request(reply):
    calls = []

    def handle(req):
        calls.append(req)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def run():
        async with OpenRouterClient(KEY, transport=httpx.MockTransport(handle)) as client:
            return await client.complete(**ARGS)

    attempt = asyncio.run(run())
    assert len(calls) == 1
    req = calls[0]
    assert req.method == "POST"
    assert str(req.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    assert req.headers["x-openrouter-cache"] == "false"
    assert json.loads(req.content) == build_payload(**ARGS)
    assert KEY not in json.dumps(asdict(attempt))
    assert attempt.metadata["latency_ms"] >= 0
    return attempt


def test_exact_payload_preserves_all_generation_defaults():
    assert build_payload(**ARGS) == {
        "model": "example/model",
        "messages": [{"role": "user", "content": "Pick one."}],
        "provider": {"only": ["example/fp8"], "allow_fallbacks": False, "require_parameters": True},
        "stream": False,
    }


def test_completion_records_usage_and_original_visible_text_only():
    data = {
        "id": "gen-abc",
        "provider": "Example",
        "model": "example/model-20261216",
        "choices": [
            {
                "message": {
                    "content": "  Octopus.\n",
                    "reasoning": "hidden",
                    "reasoning_details": [{"text": "hidden"}],
                },
                "finish_reason": "stop",
                "native_finish_reason": "end_turn",
            }
        ],
        "usage": {
            "cost": "0.0012",
            "prompt_tokens": 18,
            "completion_tokens": 46,
            "completion_tokens_details": {"reasoning_tokens": 40},
            "prompt_tokens_details": {"cached_tokens": 6},
        },
    }
    result = request(httpx.Response(200, json=data))
    assert result.status == "ok"
    assert result.response == "  Octopus.\n"
    assert result.cost_usd == 0.0012
    assert result.raw["usage"] == data["usage"]
    assert "hidden" not in json.dumps(asdict(result))
    assert (
        result.metadata.items()
        >= {
            "generation_id": "gen-abc",
            "provider": "Example",
            "model_returned": "example/model-20261216",
            "finish_reason": "stop",
            "native_finish_reason": "end_turn",
            "input_tokens": 18,
            "output_tokens": 46,
            "reasoning_tokens": 40,
            "cached_tokens": 6,
        }.items()
    )


@pytest.mark.parametrize(
    "finish,content,expected",
    [
        ("stop", "I won't answer.", "ok"),
        ("stop", "Both", "ok"),
        ("stop", "", "ok"),
        ("content_filter", None, "filtered"),
        ("length", "", "truncated"),
        ("length", None, "truncated"),
    ],
)
def test_model_outcomes_do_not_trigger_retries(finish, content, expected):
    result = request(
        httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": finish, "message": {"content": content}}],
                "usage": {"cost": 0.0002},
            },
        )
    )
    assert result.status == expected
    assert result.response == content
    assert result.cost_usd == 0.0002


def test_cache_hit_is_never_a_sample():
    result = request(
        httpx.Response(
            200,
            headers={"X-OpenRouter-Cache-Status": "Hit"},
            json={
                "choices": [{"message": {"content": "Octopus"}}],
                "usage": {"cost": 0},
            },
        )
    )
    assert result.status == "cache_hit"
    assert result.cost_usd == 0


@pytest.mark.parametrize(
    "status,expected",
    [
        (400, "fatal"),
        (401, "fatal"),
        (402, "fatal"),
        (403, "fatal"),
        (408, "retryable"),
        (429, "retryable"),
        (503, "retryable"),
    ],
)
def test_http_errors_with_non_json_body(status, expected):
    result = request(httpx.Response(status, text=f"proxy error {KEY}"))
    assert result.status == expected
    assert result.cost_usd is None


def test_embedded_error_and_retry_after_do_not_leak_headers():
    result = request(
        httpx.Response(
            200,
            json={
                "error": {
                    "code": "429",
                    "message": f"busy {KEY}",
                    "metadata": {
                        "raw": "sensitive",
                        "headers": {"Retry-After": "2", "Authorization": KEY},
                    },
                },
            },
        )
    )
    assert result.status == "retryable"
    assert result.retry_after == 2
    assert "sensitive" not in json.dumps(asdict(result))


def test_choice_error_keeps_partial_cost_and_http_date(monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 0)
    result = request(
        httpx.Response(
            200,
            headers={"Retry-After": "Thu, 01 Jan 1970 00:00:09 GMT"},
            json={
                "choices": [{"error": {"code": 502}, "finish_reason": "error"}],
                "usage": {"cost": 0.0001},
            },
        )
    )
    assert result.status == "retryable"
    assert result.retry_after == 9
    assert result.cost_usd == 0.0001


def test_moderation_is_distinct_from_an_access_error():
    result = request(
        httpx.Response(
            403,
            json={
                "error": {"code": 403, "metadata": {"reasons": ["moderated"]}},
            },
        )
    )
    assert result.status == "filtered"


def test_malformed_result_is_not_a_sample():
    result = request(httpx.Response(200, json={"choices": [], "usage": {"cost": "NaN"}}))
    assert result.status == "fatal"
    assert result.cost_usd is None


def test_timeout_does_not_claim_zero_cost():
    result = request(httpx.ReadTimeout(f"read failed {KEY}"))
    assert result.status == "retryable"
    assert result.cost_usd is None
