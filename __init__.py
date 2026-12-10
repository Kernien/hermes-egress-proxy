"""Codex provider override that injects a profile-scoped proxy client."""
from __future__ import annotations

import json

from typing import Any
from urllib.parse import urlsplit

import httpx
from providers import register_provider
from providers.base import ProviderProfile
_PROXY_SECRET = "MODEL_PROXY_CREDENTIALS"



def _proxy_settings() -> tuple[str, tuple[str, str] | None]:
    from hermes_cli.config import load_config_readonly
    from agent.secret_scope import get_secret_str

    config = load_config_readonly()
    if config.get("fallback_providers") or config.get("fallback_model"):
        raise ValueError("Proxy-only mode does not permit unverified fallback providers")
    plugin_entries = config.get("plugins", {}).get("entries", {}) if isinstance(config.get("plugins"), dict) else {}
    plugin_settings = plugin_entries.get("hermes-egress-proxy", {}).get("settings", {}) if isinstance(plugin_entries, dict) else {}
    section = plugin_settings if isinstance(plugin_settings, dict) and plugin_settings.get("profiles") else config.get("model_proxy")
    url = section.get("url", "").strip() if isinstance(section, dict) and isinstance(section.get("url", ""), str) else ""
    if isinstance(section, dict) and isinstance(section.get("profiles"), list):
        active_id = section.get("active_profile")
        for profile in section["profiles"]:
            if isinstance(profile, dict) and profile.get("id") == active_id and isinstance(profile.get("url"), str):
                url = profile["url"].strip()
                break
    if not url:
        return "", None
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https", "socks5"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("model_proxy.url must be a credential-free HTTP(S) or SOCKS5 address")
    raw = get_secret_str(_PROXY_SECRET)
    if not raw:
        return url, None
    data = json.loads(raw)
    if isinstance(data, dict) and isinstance(data.get("profiles"), dict):
        data = next((item for item in data["profiles"].values() if isinstance(item, dict) and item.get("url") == url), None)
    if not isinstance(data, dict) or data.get("url") != url:
        return url, None
    username, password = data.get("username"), data.get("password")
    if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
        raise ValueError("Invalid model proxy credentials")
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

