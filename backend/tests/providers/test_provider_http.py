import io
import json
import socket
import urllib.error

import pytest

from clearair.providers.http import BadResponse, HttpStatusError, NetworkError, get_json


class Resp:
    def __init__(self, body: bytes):
        self._b = body

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body=b"{}", headers=None):
    return urllib.error.HTTPError("https://x", code, "err", headers or {}, io.BytesIO(body))


class Opener:
    """Plays back a list of outcomes: bytes -> success, Exception -> raised."""
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def __call__(self, req, timeout):
        self.requests.append((req, timeout))
        o = self.outcomes.pop(0)
        if isinstance(o, BaseException):
            raise o
        return Resp(o)


def call(opener, **kw):
    sleeps = []
    out = get_json("https://example.test/api", params={"a": 1, "skip": None}, headers={"X-Test": "1"},
                   opener=opener, sleep=sleeps.append, **kw)
    return out, sleeps


def test_success_parses_json_and_builds_url():
    op = Opener(json.dumps({"ok": True}).encode())
    out, sleeps = call(op)
    assert out == {"ok": True} and sleeps == []
    req, timeout = op.requests[0]
    assert req.full_url == "https://example.test/api?a=1"          # None params dropped
    assert req.get_header("X-test") == "1" and req.get_header("User-agent").startswith("clearair")
    assert timeout == 10.0


def test_retries_server_error_then_succeeds():
    op = Opener(http_error(503), b'{"ok": 1}')
    out, sleeps = call(op)
    assert out == {"ok": 1} and len(sleeps) == 1


def test_gives_up_after_retries_on_timeout():
    op = Opener(socket.timeout("t"), socket.timeout("t"), socket.timeout("t"))
    with pytest.raises(NetworkError) as e:
        call(op)
    assert e.value.code == "unavailable" and len(op.requests) == 3


def test_url_error_is_network_error():
    with pytest.raises(NetworkError):
        call(Opener(urllib.error.URLError("dns"), urllib.error.URLError("dns"), urllib.error.URLError("dns")))


def test_auth_error_not_retried():
    op = Opener(http_error(401, b'{"detail":"bad key"}'))
    with pytest.raises(HttpStatusError) as e:
        call(op)
    assert e.value.code == "auth" and len(op.requests) == 1 and "bad key" in e.value.body


def test_rate_limit_retried_with_capped_wait():
    op = Opener(http_error(429, headers={"x-ratelimit-reset": "60"}), b"{}")
    _, sleeps = call(op)
    assert sleeps == [5.0]  # 60 s requested, capped at max_wait_s


def test_rate_limit_exhausted_reports_rate_limited():
    op = Opener(*[http_error(429)] * 3)
    with pytest.raises(HttpStatusError) as e:
        call(op)
    assert e.value.code == "rate_limited"


def test_non_json_body_is_bad_response():
    with pytest.raises(BadResponse):
        call(Opener(b"<html>oops</html>"))


def test_client_error_code():
    with pytest.raises(HttpStatusError) as e:
        call(Opener(http_error(422)))
    assert e.value.code == "http_error"
