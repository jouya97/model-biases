"""One OpenRouter Chat Completions attempt. The runner owns retries and storage."""

import math
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime

import httpx


@dataclass
class Attempt:
    status: str
    response: str | None = None
    cost_usd: float | None = None
    retry_after: float | None = None
    error: str | None = None
    metadata: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)


def build_payload(*, model: str, provider: str, prompt: str) -> dict:
    """Preserve provider defaults, including reasoning and sampling."""
    return {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "provider": {
            "only": [provider],
            "allow_fallbacks": False,
            "require_parameters": True,
        },
    }


def _nonnegative(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _retry_after(value) -> float | None:
    seconds = _nonnegative(value)
    if seconds is not None or not isinstance(value, str):
        return seconds
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, OverflowError, TypeError, OSError):
        return None


# Upstream errors can contain echoed headers and request bodies in metadata.raw.
_PRIVATE_FIELDS = {
    "reasoning",
    "reasoning_details",
    "reasoning_content",
    "thinking",
    "analysis",
    "authorization",
    "api_key",
    "x_api_key",
    "headers",
    "raw",
    "request",
}


def _clean(value, secret: str):
    if isinstance(value, dict):
        return {
            key: _clean(item, secret)
            for key, item in value.items()
            if key.lower().replace("-", "_") not in _PRIVATE_FIELDS
        }
    if isinstance(value, list):
        return [_clean(item, secret) for item in value]
    if isinstance(value, str) and secret in value:
        return value.replace(secret, "[redacted]")
    return value


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _parse(reply: httpx.Response, secret: str) -> Attempt:
    try:
        body = _dict(reply.json())
    except ValueError:
        # Never persist HTML error pages, proxies' diagnostics, etc.
        body = {}
    choices = body.get("choices")
    choice = _dict(choices[0]) if isinstance(choices, list) and choices else {}
    error = body.get("error") or choice.get("error")
    err = _dict(error)
    details = _dict(err.get("metadata"))
    headers = _dict(details.get("headers"))
    delay = (
        reply.headers.get("retry-after") or headers.get("Retry-After") or headers.get("retry-after")
    )

    raw = _clean(body, secret)
    safe_choice = _dict(raw["choices"][0]) if choice else {}
    msg = _dict(safe_choice.get("message"))
    usage = _dict(raw.get("usage"))
    finish = safe_choice.get("finish_reason")
    cache = reply.headers.get("x-openrouter-cache-status", "").upper()
    metadata = {
        "http_status": reply.status_code,
        "cache_status": cache or None,
        "generation_id": raw.get("id"),
        "provider": raw.get("provider"),
        "model_returned": raw.get("model"),
        "finish_reason": finish,
        "native_finish_reason": safe_choice.get("native_finish_reason"),
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "reasoning_tokens": _dict(usage.get("completion_tokens_details")).get("reasoning_tokens"),
        "cached_tokens": _dict(usage.get("prompt_tokens_details")).get("cached_tokens"),
    }
    text = msg.get("content")
    attempt = Attempt(
        status="ok",
        response=text if isinstance(text, str) else None,
        cost_usd=_nonnegative(usage.get("cost")),
        metadata=metadata,
        raw=raw,
    )

    # Cached answers are never observations. A repeated answer alone is fine.
    if cache == "HIT":
        attempt.status = "cache_hit"
        attempt.error = "OpenRouter response cache hit"
    elif finish == "content_filter" or msg.get("refusal") or details.get("reasons"):
        attempt.status = "filtered"
    elif not reply.is_success or error or finish == "error":
        # OpenRouter can embed provider errors inside HTTP 200 responses.
        code = str(err.get("code") or reply.status_code)
        status = (
            int(code) if code.isascii() and code.isdigit() and len(code) == 3 else reply.status_code
        )
        if status in (408, 429) or 500 <= status < 600:
            attempt.status = "retryable"
            attempt.retry_after = _retry_after(delay)
        else:
            attempt.status = "fatal"
        attempt.error = f"OpenRouter error {status}" if status >= 400 else "Generation error"
    elif finish == "length":
        attempt.status = "truncated"
    elif attempt.response is None:
        attempt.status = "fatal"
        attempt.error = "Missing chat completion content"
    return attempt


class OpenRouterClient:
    def __init__(self, api_key: str, timeout: float = 120, transport=None):
        self._key = api_key.strip()
        if not self._key:
            raise ValueError("Missing OpenRouter API key")
        self._http = httpx.AsyncClient(
            base_url="https://openrouter.ai/api/v1/",
            headers={
                "Authorization": f"Bearer {self._key}",
                "X-OpenRouter-Cache": "false",
            },
            timeout=timeout,
            transport=transport,
        )

    async def __aenter__(self):
        await self._http.__aenter__()
        return self

    async def __aexit__(self, *args):
        await self._http.__aexit__(*args)

    async def complete(self, *, model: str, provider: str, prompt: str) -> Attempt:
        payload = build_payload(model=model, provider=provider, prompt=prompt)
        start = time.monotonic()
        try:
            reply = await self._http.post("chat/completions", json=payload)
        except httpx.RequestError as exc:
            # A timeout can occur after billing. Save the failure, with unknown cost.
            attempt = Attempt("retryable", error=type(exc).__name__)
        else:
            attempt = _parse(reply, self._key)
        attempt.metadata["latency_ms"] = round((time.monotonic() - start) * 1000)
        return attempt
