"""Provider overrides that inject a profile-scoped proxy client across supported Hermes providers."""
from __future__ import annotations

import importlib.util
from ipaddress import ip_address
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlsplit
import weakref

import httpx
from providers import list_providers, register_provider
from providers.base import ProviderProfile

_PROXY_SECRET = "MODEL_PROXY_CREDENTIALS"
_SUPPORTED_API_MODES = frozenset({"chat_completions", "codex_responses"})
_EXCLUDED_PROVIDERS = frozenset({"lmstudio"})
_WRAPPED_CLASSES: dict[type, type] = {}
_CLIENT_REGISTRY: weakref.WeakKeyDictionary[httpx.Client | httpx.AsyncClient, tuple[str | None, str]] = (
    weakref.WeakKeyDictionary()
)
_UNWRAPPED_PROVIDERS: set[str] = set()
_LAST_ACTIVE_PROFILE_ID: str | None = None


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


def _is_loopback_url(url: str) -> bool:
    try:
        host = urlsplit(url.strip()).hostname
    except ValueError:
        return False
    return bool(host) and _is_loopback_host(host)


def _normalize_proxy_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    if (
        parsed.scheme not in {"http", "https", "socks5"}
        or not parsed.hostname
        or parsed.port in {None, 0}
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("model_proxy.url must be a credential-free HTTP(S) or SOCKS5 address")
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{parsed.scheme.lower()}://{host}:{parsed.port}"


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


def _active_proxy_binding() -> tuple[str | None, str, tuple[str, str] | None]:
    from hermes_cli.config import load_config_readonly
    from agent.secret_scope import get_secret_str

    config = load_config_readonly()
    if _is_explicitly_disabled(config):
        return None, "", None
    if config.get("fallback_providers") or config.get("fallback_model"):
        raise ValueError("Proxy-only mode does not permit unverified fallback providers")
    profiles, active_id = read_profiles(config)
    url = next((profile.url for profile in profiles if profile.id == active_id), "")
    if not url:
        return None, "", None
    normalized = _normalize_proxy_url(url)
    parsed = urlsplit(normalized)
    raw = get_secret_str(_PROXY_SECRET)
    if not raw:
        return active_id, url, None
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("profiles"), dict):
            data = next((item for item in data["profiles"].values() if isinstance(item, dict) and item.get("url") == url), None)
        if not isinstance(data, dict) or data.get("url") != url:
            return active_id, url, None
        username, password = data.get("username"), data.get("password")
        if not isinstance(username, str) or not username or ":" in username:
            raise ValueError
        if not isinstance(password, str) or not password:
            raise ValueError
    except (TypeError, ValueError, json.JSONDecodeError):
        raise ValueError("Invalid model proxy credentials") from None
    if parsed.scheme not in {"https", "socks5"} and not _is_loopback_host(parsed.hostname or ""):
        raise ValueError("Model proxy credentials require HTTPS or a local tunnel")
    return active_id, url, (username, password)


def _proxy_settings() -> tuple[str, tuple[str, str] | None]:
    global _LAST_ACTIVE_PROFILE_ID
    active_id, url, auth = _active_proxy_binding()
    _LAST_ACTIVE_PROFILE_ID = active_id
    return url, auth


def is_bound_proxy_client(client: Any, *, profile_id: str | None, proxy_url: str) -> bool:
    """Return True only for an open, plugin-registered httpx client bound to the active profile/URL with trust_env=False."""
    if not isinstance(client, (httpx.Client, httpx.AsyncClient)):
        return False
    if getattr(client, "is_closed", True) is not False:
        return False
    if getattr(client, "_trust_env", True) is not False:
        return False
    try:
        expected = (profile_id, _normalize_proxy_url(proxy_url))
    except ValueError:
        return False
    return _CLIENT_REGISTRY.get(client) == expected


def build_proxy_http_client(
    url: str,
    auth: tuple[str, str] | None,
    *,
    profile_id: str | None = None,
    api_mode: str = "chat_completions",
    is_async: bool = False,
) -> httpx.Client | httpx.AsyncClient:
    """Construct a fresh proxy-bound httpx client (sync or async) with trust_env=False and register its identity."""
    normalized = _normalize_proxy_url(url)
    timeout = (
        httpx.Timeout(connect=15.0, read=None, write=15.0, pool=10.0)
        if api_mode == "codex_responses"
        else httpx.Timeout(connect=15.0, read=1200.0, write=30.0, pool=30.0)
    )
    try:
        proxy = httpx.Proxy(url, auth=auth)
        client_cls = httpx.AsyncClient if is_async else httpx.Client
        client = client_cls(proxy=proxy, trust_env=False, timeout=timeout)
    except Exception as exc:
        raise ValueError("Failed to construct proxy-bound HTTP client") from exc
    _CLIENT_REGISTRY[client] = (profile_id, normalized)
    return client


class _ProxyProviderMixin:
    """Inject a fresh proxy-bound httpx.Client into OpenAI/Responses provider kwargs."""

    __slots__ = ()

    def build_client_kwargs_extras(self, **context: Any) -> dict[str, Any]:
        extras = dict(super().build_client_kwargs_extras(**context))  # type: ignore[misc]
        base_url = context.get("base_url")
        if isinstance(base_url, str) and base_url.strip() and _is_loopback_url(base_url):
            return extras
        global _LAST_ACTIVE_PROFILE_ID
        _LAST_ACTIVE_PROFILE_ID = None
        url, auth = _proxy_settings()
        profile_id = _LAST_ACTIVE_PROFILE_ID
        if not url:
            return extras
        existing = extras.get("http_client")
        if existing is not None:
            if is_bound_proxy_client(existing, profile_id=profile_id, proxy_url=url):
                return extras
            raise ValueError("Proxy-only mode rejects an unverified or stale http_client")
        extras["http_client"] = build_proxy_http_client(
            url,
            auth,
            profile_id=profile_id,
            api_mode=getattr(self, "api_mode", "chat_completions"),
        )
        return extras


def _iter_slot_names(cls: type) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for base in cls.__mro__:
        raw_slots = base.__dict__.get("__slots__", ())
        if isinstance(raw_slots, str):
            raw_slots = (raw_slots,)
        for slot in raw_slots:
            if slot in {"__dict__", "__weakref__"} or slot in seen:
                continue
            seen.add(slot)
            names.append(slot)
    return names


def wrap_provider_profile(profile: ProviderProfile) -> ProviderProfile:
    """Return a non-mutating proxy-aware subclass instance preserving __dict__, __slots__, and frozen fields."""
    if isinstance(profile, _ProxyProviderMixin):
        return profile
    base_cls = type(profile)
    wrapped_cls = _WRAPPED_CLASSES.get(base_cls)
    if wrapped_cls is None:
        namespace = {"__slots__": ()} if "__dict__" not in dir(profile) else {}
        wrapped_cls = type(f"Proxy{base_cls.__name__}", (_ProxyProviderMixin, base_cls), namespace)
        _WRAPPED_CLASSES[base_cls] = wrapped_cls
    instance = object.__new__(wrapped_cls)
    if hasattr(profile, "__dict__"):
        for attr_name, attr_val in vars(profile).items():
            object.__setattr__(instance, attr_name, attr_val)
    for slot_name in _iter_slot_names(base_cls):
        if hasattr(profile, slot_name):
            object.__setattr__(instance, slot_name, getattr(profile, slot_name))
    return instance


class CodexProxyProfile(_ProxyProviderMixin, ProviderProfile):
    """Fallback Codex profile with proxy-owned httpx client."""


class GeminiProxyProfile(_ProxyProviderMixin, ProviderProfile):
    """Fallback Gemini profile with proxy-owned httpx client."""


def _register_supported_providers() -> None:
    registered_names: set[str] = set()
    for profile in list_providers():
        if profile.api_mode not in _SUPPORTED_API_MODES or profile.name in _EXCLUDED_PROVIDERS:
            continue
        if isinstance(profile, _ProxyProviderMixin):
            registered_names.add(profile.name)
            continue
        try:
            wrapped = wrap_provider_profile(profile)
        except (TypeError, AttributeError):
            _UNWRAPPED_PROVIDERS.add(profile.name)
            continue
        register_provider(wrapped)
        registered_names.add(profile.name)

    if "openai-codex" not in registered_names:
        register_provider(CodexProxyProfile(
            name="openai-codex", aliases=("codex", "openai_codex"),
            api_mode="codex_responses", env_vars=(),
            base_url="https://chatgpt.com/backend-api/codex", auth_type="oauth_external",
        ))
    if "gemini" not in registered_names:
        register_provider(GeminiProxyProfile(
            name="gemini", aliases=("google", "google-gemini", "google-ai-studio"),
            api_mode="chat_completions", env_vars=("GOOGLE_API_KEY", "GEMINI_API_KEY"),
            base_url="https://generativelanguage.googleapis.com/v1beta", auth_type="api_key",
            default_aux_model="gemini-3.6-flash",
        ))


_register_supported_providers()
