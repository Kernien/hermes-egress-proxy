"""Profile-local launcher for the optional Windows redirect helper.

The launcher deliberately keeps credentials out of the elevated process command
line. It gives the helper a one-time loopback endpoint and token, then sends the
proxy configuration over that connection. This module does not auto-start the
helper; callers must invoke ``start`` explicitly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
import secrets
import socket
import subprocess
from threading import Lock, Thread
from pathlib import Path
from typing import Callable

try:
    from .helper_release import (
        HelperArtifact,
        download_artifact,
        install_helper_archive,
        verify_artifact,
        verify_authenticode,
    )
except ImportError:  # Loaded by the plugin API's isolated module loader.
    import importlib.util
    import sys

    _release_spec = importlib.util.spec_from_file_location(
        "hermes_egress_helper_release", Path(__file__).with_name("helper_release.py")
    )
    if _release_spec is None or _release_spec.loader is None:
        raise ImportError("helper release verifier is unavailable")
    _release_module = importlib.util.module_from_spec(_release_spec)
    sys.modules[_release_spec.name] = _release_module
    _release_spec.loader.exec_module(_release_module)
    HelperArtifact = _release_module.HelperArtifact
    download_artifact = _release_module.download_artifact
    install_helper_archive = _release_module.install_helper_archive
    verify_artifact = _release_module.verify_artifact
    verify_authenticode = _release_module.verify_authenticode


class HelperLaunchError(RuntimeError):
    """The helper could not be started or did not authenticate."""


@dataclass(frozen=True, slots=True)
class HelperConfig:
    proxy_type: str
    address: str
    targets: tuple[dict[str, object], ...]
    username: str = field(default="", repr=False)
    password: str = field(default="", repr=False)

    def payload(self) -> dict[str, object]:
        return {
            "type": self.proxy_type,
            "addr": self.address,
            "user": self.username,
            "password": self.password,
            "targets": list(self.targets),
        }


@dataclass(frozen=True, slots=True)
class HelperSnapshot:
    status: str
    pid: int | None = None
    message: str = ""


class HelperManager:
    """Manage one explicitly started helper for the current plugin process."""

    def __init__(
        self,
        *,
        launcher: Callable[[Path, str, str], int] | None = None,
    ) -> None:
        self._launcher = launcher or _start_elevated
        self._lock = Lock()
        self._snapshot = HelperSnapshot("inactive", message="helper is not started")
        self._connection: socket.socket | None = None

    def snapshot(self) -> HelperSnapshot:
        with self._lock:
            return self._snapshot

    def start(self, executable: Path, config: HelperConfig, timeout: float = 15.0) -> HelperSnapshot:
        _validate_config(config)
        if not executable.is_file():
            raise HelperLaunchError("redirect helper executable is not installed")
        with self._lock:
            if self._snapshot.status in {"starting", "active"}:
                raise HelperLaunchError("redirect helper is already running")
            self._snapshot = HelperSnapshot("starting", message="waiting for UAC-approved helper")

        listener: socket.socket | None = None
        try:
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(timeout)
        except OSError as exc:
            if listener is not None:
                listener.close()
            self._set_error(str(exc))
            raise HelperLaunchError("could not open helper control socket") from exc
        endpoint = f"127.0.0.1:{listener.getsockname()[1]}"
        token = secrets.token_urlsafe(32)
        connection: socket.socket | None = None
        handed_off = False
        try:
            pid = self._launcher(executable, endpoint, token)
            connection, _ = listener.accept()
            connection.settimeout(timeout)
            hello = _read_json_line(connection)
            if hello.get("token") != token:
                raise HelperLaunchError("helper authentication failed")
            connection.sendall((json.dumps(config.payload(), separators=(",", ":")) + "\n").encode())
            event = _read_json_line(connection)
            if event.get("kind") == "error":
                raise HelperLaunchError(str(event.get("message", "helper failed to start")))
            with self._lock:
                self._connection = connection
                self._snapshot = HelperSnapshot("active", pid=pid, message="redirect helper active")
            handed_off = True
            Thread(target=self._watch_connection, args=(connection, pid), daemon=True).start()
            return self.snapshot()
        except HelperLaunchError:
            self._set_error("UAC or helper launch failed")
            raise
        except (OSError, TimeoutError, ValueError) as exc:
            self._set_error(str(exc))
            raise HelperLaunchError("redirect helper did not start") from exc
        finally:
            if connection is not None and not handed_off:
                connection.close()
            listener.close()

    def start_verified(
        self,
        executable: Path,
        artifact: HelperArtifact,
        config: HelperConfig,
        timeout: float = 15.0,
    ) -> HelperSnapshot:
        """Verify a downloaded release before requesting UAC and starting it."""
        try:
            verify_artifact(executable, artifact)
            if artifact.signer_subject:
                verify_authenticode(executable, expected_subject=artifact.signer_subject)
        except (OSError, ValueError) as exc:
            self._set_error("helper artifact verification failed")
            raise HelperLaunchError("helper artifact verification failed") from exc
        return self.start(executable, config, timeout)

    def stop(self) -> HelperSnapshot:
        with self._lock:
            pid = self._snapshot.pid
            self._snapshot = HelperSnapshot("inactive", message="helper stopped by user")
            connection = self._connection
            self._connection = None
        if connection is not None:
            try:
                connection.sendall(b'{"command":"stop"}\n')
            except OSError:
                pass
            connection.close()
        return self.snapshot()

    def _watch_connection(self, connection: socket.socket, pid: int) -> None:
        try:
            while True:
                event = _read_json_line(connection)
                kind = event.get("kind")
                if kind == "status":
                    with self._lock:
                        if self._snapshot.pid == pid and self._snapshot.status == "active":
                            self._snapshot = HelperSnapshot("active", pid=pid, message="redirect helper active")
                elif kind == "error":
                    self._set_error("helper reported an error")
                    with self._lock:
                        if self._connection is connection:
                            self._connection = None
                    connection.close()
                    return
        except (OSError, TimeoutError, ValueError):
            pass
        try:
            connection.close()
        except OSError:
            pass
        with self._lock:
            if self._snapshot.pid == pid and self._snapshot.status == "active":
                self._snapshot = HelperSnapshot("degraded", pid=pid, message="helper connection closed")
                self._connection = None

    def _set_error(self, _message: str) -> None:
        with self._lock:
            self._snapshot = HelperSnapshot("error", message="redirect helper failed")


def _read_json_line(connection: socket.socket) -> dict[str, object]:
    data = bytearray()
    while len(data) < 65536:
        chunk = connection.recv(1)
        if not chunk:
            raise OSError("helper closed the launch connection")
        if chunk == b"\n":
            value = json.loads(data.decode("utf-8"))
            if not isinstance(value, dict):
                raise ValueError("helper protocol object expected")
            return value
        data.extend(chunk)
    raise ValueError("helper protocol line too large")


def _validate_config(config: HelperConfig) -> None:
    if config.proxy_type not in {"http", "https", "socks5"}:
        raise HelperLaunchError("unsupported helper proxy type")
    if not config.address or "@" in config.address:
        raise HelperLaunchError("helper address must not contain credentials")
    if not config.targets or any(not item.get("name") and not item.get("pid") for item in config.targets):
        raise HelperLaunchError("at least one named or PID-scoped target process is required")


def _start_elevated(executable: Path, endpoint: str, token: str) -> int:
    if not _is_windows():
        raise HelperLaunchError("transparent redirect helper is Windows-only")
    path = _powershell_quote(str(executable))
    endpoint_arg = _powershell_quote(endpoint)
    token_arg = _powershell_quote(token)
    script = (
        "$p = Start-Process -Verb RunAs -WindowStyle Hidden "
        f"-FilePath {path} -ArgumentList @('--config-endpoint', {endpoint_arg}, "
        f"'--config-token', {token_arg}) -PassThru; $p.Id"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if result.returncode != 0:
        raise HelperLaunchError("UAC did not start the redirect helper")
    matches = re.findall(r"\b\d+\b", result.stdout)
    if not matches:
        raise HelperLaunchError("UAC did not return a helper process id")
    return int(matches[-1])


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _is_windows() -> bool:
    import sys

    return sys.platform == "win32"
