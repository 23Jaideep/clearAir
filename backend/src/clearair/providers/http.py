"""Minimal JSON-over-HTTP helper (standard library only, so Lambda needs no packages).

``get_json`` retries timeouts, connection errors, 5xx and 429 a small number of
times with short waits, then raises one of the ``HttpProblem`` subclasses.
Providers catch these and turn them into a ``ProviderStatus``.

Providers accept a ``fetch`` callable with the same signature as ``get_json`` so
tests can substitute saved responses without any network access.
"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Mapping

USER_AGENT = "clearair-window/0.1 (hackathon prototype)"

Fetch = Callable[..., object]  # (url, params=None, headers=None) -> parsed JSON


class HttpProblem(Exception):
    """Base class; ``code`` is a short machine-readable label."""
    code = "http_problem"


class NetworkError(HttpProblem):
    code = "unavailable"


class HttpStatusError(HttpProblem):
    def __init__(self, status: int, body: str, retry_after_s: float | None = None):
        self.status = status
        self.body = body[:500]
        self.retry_after_s = retry_after_s
        super().__init__(f"HTTP {status}: {self.body[:200]}")

    @property
    def code(self) -> str:  # type: ignore[override]
        if self.status in (401, 403):
            return "auth"
        if self.status == 429:
            return "rate_limited"
        if self.status >= 500:
            return "unavailable"
        return "http_error"


class BadResponse(HttpProblem):
    code = "bad_response"


def _retry_after(headers: Mapping[str, str]) -> float | None:
    for name in ("retry-after", "x-ratelimit-reset"):
        v = headers.get(name)
        if v is not None:
            try:
                return float(v)
            except ValueError:
                pass
    return None


def get_json(
    url: str,
    params: Mapping[str, object] | None = None,
    headers: Mapping[str, str] | None = None,
    *,
    timeout_s: float = 10.0,
    retries: int = 2,
    backoff_s: float = 0.5,
    max_wait_s: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
    opener: Callable[..., object] = urllib.request.urlopen,
) -> object:
    if params:
        url = f"{url}?{urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})})

    last: HttpProblem | None = None
    for attempt in range(retries + 1):
        try:
            with opener(req, timeout=timeout_s) as resp:  # type: ignore[attr-defined]
                raw = resp.read()
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as e:
                raise BadResponse(f"response is not JSON: {e}") from None
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace") if e.fp else ""
            hdrs = {k.lower(): v for k, v in (e.headers or {}).items()}
            last = HttpStatusError(e.code, body, _retry_after(hdrs))
            if not (e.code == 429 or e.code >= 500):
                raise last from None
            wait = min(max_wait_s, last.retry_after_s or backoff_s * (2 ** attempt))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            last = NetworkError(f"{type(e).__name__}: {getattr(e, 'reason', e)}")
            wait = backoff_s * (2 ** attempt)
        if attempt < retries:
            sleep(wait)
    assert last is not None
    raise last
