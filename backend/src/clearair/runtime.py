"""Where the functions get their settings, locally and on AWS.

Locally (and in tests): ``CLEARAIR_CONFIG`` is a file path and ``OPENAQ_API_KEY`` the key.

On AWS the template sets parameter *names* instead, and the values live in SSM
Parameter Store, so the key never appears in the template, the code, or the Lambda
console's environment variables:

    CLEARAIR_CONFIG_PARAM   String parameter holding the grounds.json text
    OPENAQ_API_KEY_PARAM    SecureString parameter holding the OpenAQ key
    GEOAPIFY_API_KEY_PARAM  SecureString parameter holding the Geoapify key (ground finder)

Values are cached for 5 minutes per warm Lambda, so a config change takes effect
within minutes without a redeploy, and requests don't each call SSM.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

from .config import Config, ConfigError, load_config, parse_config

CACHE_S = 300.0
_cache: dict[str, tuple[float, Any]] = {}


def _ssm() -> Any:
    import boto3  # only on AWS; the local paths never import it
    from botocore.config import Config as BotoConfig

    return boto3.client("ssm", config=BotoConfig(retries={"max_attempts": 3, "mode": "standard"},
                                                 connect_timeout=3, read_timeout=5))


def _cached(key: str, load: Callable[[], Any], clock: Callable[[], float] = time.monotonic) -> Any:
    hit = _cache.get(key)
    if hit and clock() - hit[0] < CACHE_S:
        return hit[1]
    value = load()
    _cache[key] = (clock(), value)
    return value


def clear_cache() -> None:
    _cache.clear()


def _param(name: str, decrypt: bool) -> str:
    return _ssm().get_parameter(Name=name, WithDecryption=decrypt)["Parameter"]["Value"]


def load_runtime_config(default_path: str | Path) -> Config:
    name = os.environ.get("CLEARAIR_CONFIG_PARAM")
    if not name:
        return load_config(os.environ.get("CLEARAIR_CONFIG") or default_path)

    def load() -> Config:
        try:
            text = _param(name, decrypt=False)
        except Exception as e:  # botocore ClientError / BotoCoreError: report the kind, not internals
            code = getattr(e, "response", {}).get("Error", {}).get("Code") or type(e).__name__
            raise ConfigError([f"can't read SSM parameter {name}: {code}"]) from None
        try:
            return parse_config(json.loads(text))
        except ValueError as e:
            raise ConfigError([f"SSM parameter {name} is not valid JSON: {e}"]) from None

    return _cached(f"config:{name}", load)


def openaq_api_key() -> str | None:
    """The key, or None (the OpenAQ provider then reports ``missing_api_key``). Never logged."""
    if os.environ.get("OPENAQ_API_KEY"):
        return os.environ["OPENAQ_API_KEY"]
    name = os.environ.get("OPENAQ_API_KEY_PARAM")
    if not name:
        return None

    def load() -> str | None:
        try:
            return _param(name, decrypt=True) or None
        except Exception as e:
            code = getattr(e, "response", {}).get("Error", {}).get("Code") or type(e).__name__
            print(json.dumps({"level": "warning", "event": "openaq_key_unavailable", "param": name, "code": code}))
            return None

    return _cached(f"key:{name}", load)


def geoapify_api_key() -> str | None:
    """Geoapify key for the ground finder: ``GEOAPIFY_API_KEY`` locally, or the SecureString
    named by ``GEOAPIFY_API_KEY_PARAM`` on AWS. None if neither is set. Never logged."""
    if os.environ.get("GEOAPIFY_API_KEY"):
        return os.environ["GEOAPIFY_API_KEY"]
    name = os.environ.get("GEOAPIFY_API_KEY_PARAM")
    if not name:
        return None

    def load() -> str | None:
        try:
            return _param(name, decrypt=True) or None
        except Exception as e:
            code = getattr(e, "response", {}).get("Error", {}).get("Code") or type(e).__name__
            print(json.dumps({"level": "warning", "event": "geoapify_key_unavailable", "param": name, "code": code}))
            return None

    return _cached(f"key:{name}", load)
