"""Codex and Gemini provider overrides that inject a profile-scoped proxy client."""
from __future__ import annotations

import importlib.util
from ipaddress import ip_address
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlsplit

import httpx
from providers import register_provider
from providers.base import ProviderProfile

_PROXY_SECRET = "MODEL_PROXY_CREDENTIALS"


def _load_local_module(module_name: str, filename: str):
    path = Path(__file__).parent / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load plugin module {filename}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_profile_module = _load_local_module("hermes_egress_proxy_profiles_provider", "proxy_profiles.py")
read_profiles = _profile_module.read_profiles


def _is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _is_explicitly_disabled(config: dict[str, Any]) -> bool:
    plugins = config.get("plugins")
    if not isinstance(plugins, dict):
        return False
    entries = plugins.get("entries")
    if not isinstance(entries, dict):
        return False
    entry = entries.get("hermes-egress-proxy")
    if not isinstance(entry, dict):
        return False
    settings = entry.get("settings")
    return isinstance(settings, dict) and settings.get("enabled") is False


def _proxy_settings() -> tuple[str, tuple[str, str] | None]:
    from hermes_cli.config import load_config_readonly
    from agent.secret_scope import get_secret_str

    config = load_config_readonly()
    if _is_explicitly_disabled(config):
        return "", None
    if config.get("fallback_providers") or config.get("fallback_model"):
        raise ValueError("Proxy-only mode does not permit unverified fallback providers")
    profiles, active_id = read_profiles(config)
    url = next((profile.url for profile in profiles if profile.id == active_id), "")
    if not url:
        return "", None
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https", "socks5"}
        or not parsed.hostname
        or parsed.port == 0
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("model_proxy.url must be a credential-free HTTP(S) or SOCKS5 address")
    raw = get_secret_str(_PROXY_SECRET)
    if not raw:
        return url, None
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("profiles"), dict):
            data = next((item for item in data["profiles"].values() if isinstance(item, dict) and item.get("url") == url), None)
        if not isinstance(data, dict) or data.get("url") != url:
            return url, None
        username, password = data.get("username"), data.get("password")
        if not isinstance(username, str) or not username or ":" in username:
            raise ValueError
        if not isinstance(password, str) or not password:
            raise ValueError
    except (TypeError, ValueError, json.JSONDecodeError):
        raise ValueError("Invalid model proxy credentials") from None
    if parsed.scheme not in {"https", "socks5"} and not _is_loopback_host(parsed.hostname):
        raise ValueError("Model proxy credentials require HTTPS or a local tunnel")
    return url, (username, password)


class CodexProxyProfile(ProviderProfile):
    def build_client_kwargs_extras(self, **context: Any) -> dict[str, Any]:
        url, auth = _proxy_settings()
        if not url:
            return {}
        return {"http_client": httpx.Client(
            proxy=httpx.Proxy(url, auth=auth),
            trust_env=False,
            timeout=httpx.Timeout(connect=15.0, read=None, write=15.0, pool=10.0),
        )}


class GeminiProxyProfile(ProviderProfile):
    """Gemini native REST profile with the same proxy-owned httpx client."""

    def build_client_kwargs_extras(self, **context: Any) -> dict[str, Any]:
        url, auth = _proxy_settings()
        if not url:
            return {}
        return {"http_client": httpx.Client(
            proxy=httpx.Proxy(url, auth=auth),
            trust_env=False,
            timeout=httpx.Timeout(connect=15.0, read=1200.0, write=30.0, pool=30.0),
        )}


register_provider(CodexProxyProfile(
    name="openai-codex", aliases=("codex", "openai_codex"),
    api_mode="codex_responses", env_vars=(),
    base_url="https://chatgpt.com/backend-api/codex", auth_type="oauth_external",
))
register_provider(GeminiProxyProfile(
    name="gemini", aliases=("google", "google-gemini", "google-ai-studio"),
    api_mode="chat_completions", env_vars=("GOOGLE_API_KEY", "GEMINI_API_KEY"),
    base_url="https://generativelanguage.googleapis.com/v1beta", auth_type="api_key",
    default_aux_model="gemini-3.6-flash",
))
