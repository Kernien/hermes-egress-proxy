"""Plugin-scoped proxy status API for the Desktop half."""
from __future__ import annotations

from dataclasses import dataclass
from ipaddress import ip_address
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException

from agent.secret_scope import get_secret_str
from hermes_cli.config import load_config, load_config_readonly, save_config


router = APIRouter()
_SECRET_NAME = "MODEL_PROXY_CREDENTIALS"
_TRACE_URL = "https://www.cloudflare.com/cdn-cgi/trace"


def _load_local_module(module_name: str, filename: str):
    path = Path(__file__).parent / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load plugin module {filename}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_profile_module = _load_local_module("hermes_egress_proxy_profiles", "../proxy_profiles.py")
read_profiles = _profile_module.read_profiles
serialize_profiles = _profile_module.serialize_profiles
add_profile = _profile_module.add_profile
select_profile = _profile_module.select_profile
remove_profile = _profile_module.remove_profile
_helper_module = _load_local_module("hermes_egress_proxy_helper", "helper_manager.py")
HelperConfig = _helper_module.HelperConfig
HelperLaunchError = _helper_module.HelperLaunchError
HelperManager = _helper_module.HelperManager
HelperArtifact = _helper_module.HelperArtifact
download_artifact = _helper_module.download_artifact
install_helper_archive = _helper_module.install_helper_archive
verify_artifact = _helper_module.verify_artifact
verify_authenticode = _helper_module.verify_authenticode
_HELPER_MANAGER = HelperManager()


@dataclass(frozen=True, slots=True)
class _Probe:
    status: Literal["reachable", "invalid", "unreachable", "disabled"]
    country_code: str | None = None
    latency_ms: int | None = None


@dataclass(frozen=True, slots=True)
class _HelperStatus:
    status: Literal["starting", "active", "degraded", "error", "inactive", "unavailable"]
    reason: str
    coverage: str = "ipv4-tcp"


@dataclass(frozen=True, slots=True)
class _RouteState:
    enabled: bool
    active_profile: str | None
    url: str


def _is_explicitly_disabled(config: dict[str, object]) -> bool:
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


def _read_route_state(config: dict[str, object]) -> _RouteState:
    if _is_explicitly_disabled(config):
        return _RouteState(enabled=False, active_profile=None, url="")
    profiles, active_id = read_profiles(config)
    url = next((profile.url for profile in profiles if profile.id == active_id), "")
    return _RouteState(enabled=bool(active_id and url), active_profile=active_id, url=url)


def _capture_applied_state() -> _RouteState:
    try:
        return _read_route_state(load_config_readonly())
    except Exception:
        return _RouteState(enabled=False, active_profile=None, url="")


_APPLIED_STATE = _capture_applied_state()
_PENDING_RESTART = False


def _configured_url() -> str:
    config = load_config_readonly()
    if _is_explicitly_disabled(config):
        return ""
    if config.get("fallback_providers") or config.get("fallback_model"):
        raise ValueError("Proxy-only mode does not permit unverified fallback providers")
    profiles, active_id = read_profiles(config)
    return next((profile.url for profile in profiles if profile.id == active_id), "")


def _is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _auth(url: str, scheme: str, host: str | None) -> tuple[str, str] | None:
    raw = get_secret_str(_SECRET_NAME)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("profiles"), dict):
            data = next((item for item in data["profiles"].values() if isinstance(item, dict) and item.get("url") == url), None)
        if not isinstance(data, dict) or data.get("url") != url:
            return None
        username, password = data.get("username"), data.get("password")
        if not isinstance(username, str) or not username or ":" in username:
            raise ValueError
        if not isinstance(password, str) or not password:
            raise ValueError
    except (TypeError, ValueError, json.JSONDecodeError):
        raise ValueError("Invalid model proxy credentials") from None
    if scheme not in {"https", "socks5"} and not _is_loopback_host(host or ""):
        raise ValueError("Model proxy credentials require HTTPS or a local tunnel")
    return username, password


def _proxy(url: str) -> httpx.Proxy:
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https", "socks5"} or not parsed.hostname:
            raise ValueError
        if parsed.port == 0 or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise ValueError
        if parsed.username is not None or parsed.password is not None:
            raise ValueError
        return httpx.Proxy(url, auth=_auth(url, parsed.scheme, parsed.hostname))
    except (ValueError, httpx.InvalidURL):
        raise ValueError("model_proxy.url must be an HTTP(S) or SOCKS5 proxy address") from None


def _probe(url: str) -> _Probe:
    if not url:
        return _Probe("disabled")
    try:
        proxy = _proxy(url)
    except ValueError:
        return _Probe("invalid")
    try:
        with httpx.Client(proxy=proxy, trust_env=False, timeout=5.0) as client:
            started = monotonic()
            response = client.get(_TRACE_URL)
            response.raise_for_status()
            latency_ms = round((monotonic() - started) * 1000)
        fields = dict(line.split("=", 1) for line in response.text.splitlines() if "=" in line)
        ip_address(fields.get("ip", ""))
        country = fields.get("loc", "")
        country_code = country if len(country) == 2 and country.isascii() and country.isupper() and country.isalpha() else None
    except (httpx.HTTPError, ValueError):
        return _Probe("unreachable")
    return _Probe("reachable", country_code, latency_ms)


def _helper_status() -> _HelperStatus:
    """Report helper availability without claiming that traffic is redirected."""
    snapshot = _HELPER_MANAGER.snapshot()
    if snapshot.status != "inactive":
        return _HelperStatus(snapshot.status, snapshot.message)
    if sys.platform != "win32":
        return _HelperStatus("unavailable", "Windows-only component")
    helper_root = Path(__file__).resolve().parents[1] / "redirect-helper"
    root = helper_root / "dist"
    required = (root / "hermes-redirect.exe", root / "WinDivert.dll", root / "WinDivert64.sys")
    if not all(path.is_file() for path in required):
        return _HelperStatus("unavailable", "helper binary or WinDivert runtime is not installed")
    manifest_path = helper_root / "release-manifest.json"
    if manifest_path.is_file():
        try:
            artifact = HelperArtifact.from_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
            if artifact.executable_sha256:
                verify_artifact(
                    required[0],
                    HelperArtifact(artifact.version, required[0].name, artifact.executable_sha256, artifact.download_url),
                )
        except (OSError, ValueError, json.JSONDecodeError):
            return _HelperStatus("unavailable", "helper update required")
    return _HelperStatus("inactive", "helper is installed but not started")


@router.get("/status")
def status() -> dict[str, object]:
    config = load_config_readonly()
    saved = _read_route_state(config)
    restart_required = _PENDING_RESTART or (saved != _APPLIED_STATE)
    try:
        result = _probe(_configured_url())
    except ValueError:
        return {
            "status": "invalid",
            "saved": {"enabled": saved.enabled, "active_profile": saved.active_profile},
            "applied": None if _PENDING_RESTART else {"enabled": _APPLIED_STATE.enabled, "active_profile": _APPLIED_STATE.active_profile},
            "restart_required": restart_required,
        }
    payload: dict[str, object] = {
        "status": result.status,
        "protection_mode": "provider",
        "saved": {"enabled": saved.enabled, "active_profile": saved.active_profile},
        "applied": None if _PENDING_RESTART else {"enabled": _APPLIED_STATE.enabled, "active_profile": _APPLIED_STATE.active_profile},
        "restart_required": restart_required,
    }
    if result.country_code is not None:
        payload["country_code"] = result.country_code
    if result.latency_ms is not None:
        payload["latency_ms"] = result.latency_ms
    return payload


_SETTINGS_PRESERVE_KEYS = {
    ("plugins", "entries", "hermes-egress-proxy", "settings", "enabled"),
    ("plugins", "entries", "hermes-egress-proxy", "settings", "active_profile"),
    ("plugins", "entries", "hermes-egress-proxy", "settings", "profiles"),
}


def _plugin_settings(config: dict[str, object]) -> dict[str, object]:
    plugins = config.setdefault("plugins", {})
    if not isinstance(plugins, dict):
        raise HTTPException(status_code=400, detail="plugin settings are invalid")
    entries = plugins.setdefault("entries", {})
    if not isinstance(entries, dict):
        raise HTTPException(status_code=400, detail="plugin settings are invalid")
    entry = entries.setdefault("hermes-egress-proxy", {})
    if not isinstance(entry, dict):
        raise HTTPException(status_code=400, detail="plugin settings are invalid")
    settings = entry.setdefault("settings", {})
    if not isinstance(settings, dict):
        raise HTTPException(status_code=400, detail="plugin settings are invalid")
    return settings


@router.get("/proxies")
def proxies() -> dict[str, object]:
    config = load_config_readonly()
    profiles, active_id = read_profiles(config)
    return {"profiles": serialize_profiles(profiles), "active_profile": active_id}


@router.post("/proxies")
def create_proxy(payload: dict[str, object]) -> dict[str, object]:
    """Add a named credential-free proxy profile without touching protected credentials."""
    name = payload.get("name")
    url = payload.get("url")
    if not isinstance(name, str) or not isinstance(url, str):
        raise HTTPException(status_code=400, detail="name and url are required")
    config = load_config()
    try:
        profiles, active_id = add_profile(config, name, url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    settings = _plugin_settings(config)
    serialized = serialize_profiles(profiles)
    was_disabled = settings.get("enabled") is False
    settings["profiles"] = serialized
    if was_disabled:
        settings["active_profile"] = ""
        settings["enabled"] = False
        returned_active = None
    else:
        settings["active_profile"] = active_id
        settings["enabled"] = True
        returned_active = active_id
    save_config(config, merge_existing=True, preserve_keys=_SETTINGS_PRESERVE_KEYS)
    persisted_profiles, _ = read_profiles(load_config_readonly())
    if [p.id for p in persisted_profiles] != [item["id"] for item in serialized]:
        raise HTTPException(status_code=500, detail="proxy profile creation was not persisted")
    restart_required = not was_disabled
    if restart_required:
        global _PENDING_RESTART
        _PENDING_RESTART = True
    return {
        "profiles": serialized,
        "active_profile": returned_active,
        "saved": True,
        "applied": False,
        "restart_required": restart_required,
    }


@router.delete("/proxies/{profile_id}")
def delete_proxy(profile_id: str) -> dict[str, object]:
    """Delete a saved proxy profile without modifying protected credentials."""
    config = load_config()
    try:
        profiles, next_active = remove_profile(config, profile_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="unknown proxy profile") from None
    if next_active is None and _HELPER_MANAGER.snapshot().status in {"active", "starting", "degraded"}:
        _HELPER_MANAGER.stop()
    settings = _plugin_settings(config)
    serialized = serialize_profiles(profiles)
    settings["profiles"] = serialized
    if next_active is None:
        settings["active_profile"] = ""
        settings["enabled"] = False
    else:
        settings["active_profile"] = next_active
    save_config(config, merge_existing=True, preserve_keys=_SETTINGS_PRESERVE_KEYS)
    persisted_profiles, _ = read_profiles(load_config_readonly())
    if any(p.id == profile_id for p in persisted_profiles):
        raise HTTPException(status_code=500, detail="proxy profile deletion was not persisted")
    global _PENDING_RESTART
    _PENDING_RESTART = True
    return {
        "profiles": serialized,
        "active_profile": next_active,
        "saved": True,
        "applied": False,
        "restart_required": True,
    }


@router.post("/proxies/select")
def select_proxy(payload: dict[str, object]) -> dict[str, object]:
    """Persist the selected profile without touching protected credentials."""
    profile_id = payload.get("profile_id")
    if not isinstance(profile_id, str):
        raise HTTPException(status_code=400, detail="profile_id is required")
    config = load_config()
    try:
        selected = select_profile(config, profile_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="unknown proxy profile") from None

    settings = _plugin_settings(config)
    profiles, _ = read_profiles(config)
    settings["profiles"] = serialize_profiles(profiles)
    settings["active_profile"] = selected
    settings["enabled"] = True
    save_config(config, merge_existing=True, preserve_keys=_SETTINGS_PRESERVE_KEYS)
    read_back = _read_route_state(load_config_readonly())
    if not (read_back.enabled and read_back.active_profile == selected):
        raise HTTPException(status_code=500, detail="proxy selection was not persisted")
    global _PENDING_RESTART
    _PENDING_RESTART = True
    return {
        "active_profile": selected,
        "saved": True,
        "applied": False,
        "restart_required": True,
    }


@router.post("/proxies/disable")
def disable_proxy() -> dict[str, object]:
    """Disable proxy routing while preserving the saved profiles and secrets."""
    if _HELPER_MANAGER.snapshot().status in {"active", "starting", "degraded"}:
        _HELPER_MANAGER.stop()
    config = load_config()
    settings = _plugin_settings(config)
    profiles, _ = read_profiles(config)
    expected_ids = [profile.id for profile in profiles]
    settings["profiles"] = serialize_profiles(profiles)
    settings["active_profile"] = ""
    settings["enabled"] = False
    save_config(config, merge_existing=True, preserve_keys=_SETTINGS_PRESERVE_KEYS)
    persisted = load_config_readonly()
    read_back = _read_route_state(persisted)
    persisted_profiles, _ = read_profiles(persisted)
    if read_back.enabled or read_back.active_profile is not None or [p.id for p in persisted_profiles] != expected_ids:
        raise HTTPException(status_code=500, detail="proxy disable was not persisted")
    global _PENDING_RESTART
    _PENDING_RESTART = True
    return {
        "status": "disabled",
        "saved": True,
        "applied": False,
        "restart_required": True,
    }


@router.get("/helper/status")
def helper_status() -> dict[str, object]:
    result = _helper_status()
    return {
        "status": result.status,
        "reason": result.reason,
        "coverage": result.coverage,
        "protection_mode": "provider+helper" if result.status == "active" else "provider",
    }


@router.get("/helper/release")
def helper_release() -> dict[str, object]:
    """Expose only pinned release metadata; absence is an explicit unavailable state."""
    manifest_path = Path(__file__).resolve().parents[1] / "redirect-helper" / "release-manifest.json"
    if not manifest_path.is_file():
        return {"status": "unavailable", "reason": "no pinned helper release is configured"}
    try:
        artifact = HelperArtifact.from_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError):
        return {"status": "invalid", "reason": "helper release manifest is invalid"}
    return {
        "status": "available",
        "version": artifact.version,
        "filename": artifact.filename,
        "download_url": artifact.download_url,
        "signer_subject": artifact.signer_subject,
    }


@router.post("/helper/download")
def download_helper() -> dict[str, object]:
    """Download and verify the pinned helper without starting it or requesting UAC."""
    manifest_path = Path(__file__).resolve().parents[1] / "redirect-helper" / "release-manifest.json"
    if not manifest_path.is_file():
        raise HTTPException(status_code=404, detail="no pinned helper release is configured")
    try:
        artifact = HelperArtifact.from_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
        install_root = Path(__file__).resolve().parents[1] / "redirect-helper" / "dist"
        with tempfile.TemporaryDirectory() as temporary_directory:
            archive = download_artifact(artifact, Path(temporary_directory))
            published = install_helper_archive(
                archive,
                install_root,
                signer_subject=artifact.signer_subject,
            )
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="helper release could not be downloaded or verified") from exc
    return {"status": "downloaded", "files": [path.name for path in published]}


@router.post("/helper/start")
def start_helper() -> dict[str, object]:
    """Explicitly start the helper for this gateway process and its children."""
    if sys.platform != "win32":
        raise HTTPException(status_code=400, detail="transparent helper is Windows-only")
    try:
        url = _configured_url()
        parsed = urlsplit(url)
        auth = _auth(url, parsed.scheme, parsed.hostname)
        _proxy(url)
        executable = Path(__file__).resolve().parents[1] / "redirect-helper" / "dist" / "hermes-redirect.exe"
        manifest_path = Path(__file__).resolve().parents[1] / "redirect-helper" / "release-manifest.json"
        if not manifest_path.is_file():
            raise HelperLaunchError("no pinned helper release is configured")
        artifact = HelperArtifact.from_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
        if not artifact.executable_sha256:
            raise HelperLaunchError("helper executable checksum is missing")
        verify_artifact(
            executable,
            HelperArtifact(artifact.version, executable.name, artifact.executable_sha256, artifact.download_url),
        )
        if artifact.signer_subject:
            verify_authenticode(executable, expected_subject=artifact.signer_subject)
        snapshot = _HELPER_MANAGER.start(
            executable,
            HelperConfig(
                proxy_type=parsed.scheme,
                address=f"{parsed.hostname}:{parsed.port}",
                username=auth[0] if auth else "",
                password=auth[1] if auth else "",
                targets=({"pid": os.getpid()},),
            ),
        )
    except (OSError, ValueError, HelperLaunchError):
        raise HTTPException(status_code=400, detail="redirect helper could not be started") from None
    return {
        "status": snapshot.status,
        "message": snapshot.message,
        "coverage": "ipv4-tcp",
        "protection_mode": "provider+helper",
    }


@router.post("/helper/stop")
def stop_helper() -> dict[str, object]:
    snapshot = _HELPER_MANAGER.stop()
    return {
        "status": snapshot.status,
        "message": snapshot.message,
        "coverage": "ipv4-tcp",
        "protection_mode": "provider",
    }
