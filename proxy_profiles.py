"""Profile-scoped named proxy entries for Hermes Egress Proxy."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any
from urllib.parse import urlsplit

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")


@dataclass(frozen=True, slots=True)
class ProxyProfile:
    id: str
    name: str
    url: str


def _validate_url(url: str) -> str:
    value = url.strip()
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https", "socks5"} or not parsed.hostname:
        raise ValueError("proxy URL must be an HTTP(S) or SOCKS5 address")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("proxy URL must not contain credentials")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("proxy URL must contain only scheme, host, and port")
    if parsed.port is None or not 1 <= parsed.port <= 65535:
        raise ValueError("proxy URL must contain a valid port")
    return value


def _profile_id(name: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not _ID_RE.fullmatch(value):
        raise ValueError("proxy name must contain at least one letter or number")
    return value


def read_profiles(config: dict[str, Any]) -> tuple[list[ProxyProfile], str | None]:
    plugin_entries = config.get("plugins", {}).get("entries", {}) if isinstance(config.get("plugins"), dict) else {}
    plugin_settings = plugin_entries.get("hermes-egress-proxy", {}).get("settings", {}) if isinstance(plugin_entries, dict) else {}
    section = plugin_settings if isinstance(plugin_settings, dict) and plugin_settings.get("profiles") else config.get("model_proxy")
    if not isinstance(section, dict):
        return [], None
    raw_profiles = section.get("profiles")
    profiles: list[ProxyProfile] = []
    if isinstance(raw_profiles, list):
        for raw in raw_profiles:
            if not isinstance(raw, dict):
                continue
            profile_id = raw.get("id")
            name = raw.get("name")
            url = raw.get("url")
            if not all(isinstance(item, str) for item in (profile_id, name, url)):
                continue
            try:
                if not _ID_RE.fullmatch(profile_id) or not name.strip():
                    continue
                profiles.append(ProxyProfile(profile_id, name.strip(), _validate_url(url)))
            except ValueError:
                continue
    if not profiles:
        legacy_url = section.get("url")
        if isinstance(legacy_url, str) and legacy_url.strip():
            try:
                profiles = [ProxyProfile("default", "Default", _validate_url(legacy_url))]
            except ValueError:
                profiles = []
    if section is plugin_settings and plugin_settings.get("enabled") is False:
        return profiles, None
    active = section.get("active_profile")
    active_id = active if isinstance(active, str) and any(p.id == active for p in profiles) else None
    if active_id is None and profiles:
        active_id = profiles[0].id
    return profiles, active_id


def add_profile(config: dict[str, Any], name: str, url: str) -> tuple[list[ProxyProfile], str]:
    profiles, active_id = read_profiles(config)
    profile = ProxyProfile(_profile_id(name), name.strip(), _validate_url(url))
    if not profile.name:
        raise ValueError("proxy name is required")
    if any(item.id == profile.id for item in profiles):
        raise ValueError("a proxy with this name already exists")
    profiles = [*profiles, profile]
    return profiles, active_id or profile.id


def select_profile(config: dict[str, Any], profile_id: str) -> str:
    profiles, _ = read_profiles(config)
    if not any(item.id == profile_id for item in profiles):
        raise ValueError("unknown proxy profile")
    return profile_id


def remove_profile(config: dict[str, Any], profile_id: str) -> tuple[list[ProxyProfile], str | None]:
    profiles, active_id = read_profiles(config)
    remaining = [item for item in profiles if item.id != profile_id]
    if len(remaining) == len(profiles):
        raise ValueError("unknown proxy profile")
    next_active = None if active_id == profile_id else active_id
    return remaining, next_active


def serialize_profiles(profiles: list[ProxyProfile]) -> list[dict[str, str]]:
    return [{"id": item.id, "name": item.name, "url": item.url} for item in profiles]
