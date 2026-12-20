import json

import pytest

from clearair import runtime
from clearair.config import ConfigError

GROUNDS = {
    "timezone": "Asia/Kolkata", "aqi_standard": "naqi",
    "practice_hours": {"start": 7, "end": 18, "window_hours": 2}, "station_search_radius_km": 25,
    "grounds": [{"id": "g1", "name": "Ground One", "lat": 28.5, "lon": 77.2, "ground_type": "real", "note": None}],
}


class FakeSSM:
    def __init__(self, values=None, error=None):
        self.values, self.error, self.calls = values or {}, error, []

    def get_parameter(self, Name, WithDecryption):
        self.calls.append((Name, WithDecryption))
        if self.error:
            raise self.error
        return {"Parameter": {"Value": self.values[Name]}}


class FakeClientError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    runtime.clear_cache()
    for k in ("CLEARAIR_CONFIG", "CLEARAIR_CONFIG_PARAM", "OPENAQ_API_KEY", "OPENAQ_API_KEY_PARAM",
              "GEOAPIFY_API_KEY", "GEOAPIFY_API_KEY_PARAM"):
        monkeypatch.delenv(k, raising=False)
    yield
    runtime.clear_cache()


def use(monkeypatch, ssm):
    monkeypatch.setattr(runtime, "_ssm", lambda: ssm)
    return ssm


def test_local_file_path_wins_without_param(monkeypatch, tmp_path):
    f = tmp_path / "g.json"
    f.write_text(json.dumps(GROUNDS), encoding="utf-8")
    monkeypatch.setenv("CLEARAIR_CONFIG", str(f))
    monkeypatch.setattr(runtime, "_ssm", lambda: pytest.fail("SSM must not be called locally"))
    assert runtime.load_runtime_config("/nope").grounds[0].id == "g1"


def test_config_from_ssm_is_cached(monkeypatch):
    ssm = use(monkeypatch, FakeSSM({"/clearair/grounds": json.dumps(GROUNDS)}))
    monkeypatch.setenv("CLEARAIR_CONFIG_PARAM", "/clearair/grounds")
    assert runtime.load_runtime_config("/nope").grounds[0].name == "Ground One"
    runtime.load_runtime_config("/nope")
    assert ssm.calls == [("/clearair/grounds", False)]


def test_cache_expires(monkeypatch):
    t = [0.0]
    calls = []
    load = lambda: calls.append(1) or len(calls)
    assert runtime._cached("k", load, clock=lambda: t[0]) == 1
    t[0] = runtime.CACHE_S - 1
    assert runtime._cached("k", load, clock=lambda: t[0]) == 1
    t[0] = runtime.CACHE_S + 1
    assert runtime._cached("k", load, clock=lambda: t[0]) == 2


def test_ssm_config_errors_are_config_errors(monkeypatch):
    monkeypatch.setenv("CLEARAIR_CONFIG_PARAM", "/clearair/grounds")
    use(monkeypatch, FakeSSM(error=FakeClientError("ParameterNotFound")))
    with pytest.raises(ConfigError) as e:
        runtime.load_runtime_config("/nope")
    assert "ParameterNotFound" in e.value.problems[0]
    runtime.clear_cache()
    use(monkeypatch, FakeSSM({"/clearair/grounds": "{not json"}))
    with pytest.raises(ConfigError) as e:
        runtime.load_runtime_config("/nope")
    assert "not valid JSON" in e.value.problems[0]


def test_key_env_wins_then_ssm_securestring(monkeypatch):
    monkeypatch.setenv("OPENAQ_API_KEY", "local-key")
    assert runtime.openaq_api_key() == "local-key"
    monkeypatch.delenv("OPENAQ_API_KEY")
    assert runtime.openaq_api_key() is None
    monkeypatch.setenv("OPENAQ_API_KEY_PARAM", "/clearair/openaq-api-key")
    ssm = use(monkeypatch, FakeSSM({"/clearair/openaq-api-key": "s3cret"}))
    assert runtime.openaq_api_key() == "s3cret"
    assert ssm.calls == [("/clearair/openaq-api-key", True)]


def test_key_failure_is_none_and_never_logs_the_key(monkeypatch, capsys):
    monkeypatch.setenv("OPENAQ_API_KEY_PARAM", "/clearair/openaq-api-key")
    use(monkeypatch, FakeSSM(error=FakeClientError("AccessDeniedException")))
    assert runtime.openaq_api_key() is None
    log = json.loads(capsys.readouterr().out)
    assert log["event"] == "openaq_key_unavailable" and log["code"] == "AccessDeniedException"


def test_geoapify_key_env_wins_then_ssm_securestring(monkeypatch):
    monkeypatch.setenv("GEOAPIFY_API_KEY", "local-geo")
    assert runtime.geoapify_api_key() == "local-geo"
    monkeypatch.delenv("GEOAPIFY_API_KEY")
    assert runtime.geoapify_api_key() is None
    monkeypatch.setenv("GEOAPIFY_API_KEY_PARAM", "/clearair/geoapify-api-key")
    ssm = use(monkeypatch, FakeSSM({"/clearair/geoapify-api-key": "geo-s3cret"}))
    assert runtime.geoapify_api_key() == "geo-s3cret"
    runtime.geoapify_api_key()
    assert ssm.calls == [("/clearair/geoapify-api-key", True)]  # cached


def test_geoapify_key_failure_is_none_and_never_logs_the_key(monkeypatch, capsys):
    monkeypatch.setenv("GEOAPIFY_API_KEY_PARAM", "/clearair/geoapify-api-key")
    use(monkeypatch, FakeSSM(error=FakeClientError("AccessDeniedException")))
    assert runtime.geoapify_api_key() is None
    log = json.loads(capsys.readouterr().out)
    assert log["event"] == "geoapify_key_unavailable" and log["code"] == "AccessDeniedException"