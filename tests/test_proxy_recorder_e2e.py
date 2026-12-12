"""Offline socket-level proxy recorder E2E tests for Hermes Egress Proxy."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

import httpx

PLUGIN_ROOT = str(Path(__file__).resolve().parents[1])
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)

proxy_plugin = importlib.import_module("__init__")


class _ProxyRecorderServer:
    """Minimal local HTTP proxy recorder that logs sanitized request metadata only."""

    def __init__(self, *, fail_first: int = 0) -> None:
        self.events: list[dict[str, object]] = []
        self._fail_remaining = fail_first
        self._lock = threading.Lock()
        recorder = self

        class _Handler(BaseHTTPRequestHandler):
            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length:
                    self.rfile.read(length)
                with recorder._lock:
                    should_fail = recorder._fail_remaining > 0
                    if should_fail:
                        recorder._fail_remaining -= 1
                    recorder.events.append({
                        "method": method,
                        "target": self.path.split("?", 1)[0],
                        "has_proxy_auth": "Proxy-Authorization" in self.headers,
                    })
                if should_fail:
                    self.send_response(503)
                    self.send_header("Content-Length", "11")
                    self.end_headers()
                    self.wfile.write(b"unavailable")
                    return
                body = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                self._handle("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._handle("POST")

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _profile_config(active: str, profiles: list[dict[str, str]]) -> dict[str, object]:
    return {
        "plugins": {
            "entries": {
                "hermes-egress-proxy": {
                    "settings": {
                        "enabled": True,
                        "active_profile": active,
                        "profiles": profiles,
                    }
                }
            }
        }
    }


class ProxyRecorderE2ETests(unittest.TestCase):
    def test_two_profiles_route_to_distinct_recorders_and_ignore_ambient_env(self) -> None:
        rec_a = _ProxyRecorderServer()
        rec_b = _ProxyRecorderServer()
        trap = _ProxyRecorderServer()
        try:
            profiles = [
                {"id": "alpha", "name": "Alpha", "url": rec_a.url},
                {"id": "beta", "name": "Beta", "url": rec_b.url},
            ]
            wrapped = proxy_plugin.wrap_provider_profile(
                proxy_plugin.ProviderProfile(
                    name="openrouter-e2e",
                    api_mode="chat_completions",
                    base_url="http://model-api.test/v1",
                )
            )
            env_trap = {
                "HTTP_PROXY": trap.url,
                "HTTPS_PROXY": trap.url,
                "ALL_PROXY": trap.url,
            }
            with patch.dict(os.environ, env_trap, clear=False), \
                    patch("agent.secret_scope.get_secret_str", return_value=""):
                with patch("hermes_cli.config.load_config_readonly", return_value=_profile_config("alpha", profiles)):
                    client_a = wrapped.build_client_kwargs_extras(base_url="http://model-api.test/v1")["http_client"]
                with patch("hermes_cli.config.load_config_readonly", return_value=_profile_config("beta", profiles)):
                    client_b = wrapped.build_client_kwargs_extras(base_url="http://model-api.test/v1")["http_client"]
                try:
                    resp_a = client_a.post("http://model-api.test/v1/chat/completions", json={"model": "m1"})
                    resp_b = client_b.post("http://model-api.test/v1/chat/completions", json={"model": "m2"})
                finally:
                    client_a.close()
                    client_b.close()

            self.assertEqual(resp_a.status_code, 200)
            self.assertEqual(resp_b.status_code, 200)
            self.assertEqual(len(rec_a.events), 1)
            self.assertEqual(len(rec_b.events), 1)
            self.assertEqual(trap.events, [])
            self.assertFalse(proxy_plugin.is_bound_proxy_client(client_a, profile_id="beta", proxy_url=rec_b.url))
        finally:
            rec_a.close()
            rec_b.close()
            trap.close()

    def test_retry_stays_on_proxy_and_outage_fails_closed(self) -> None:
        rec = _ProxyRecorderServer(fail_first=1)
        try:
            profiles = [{"id": "primary", "name": "Primary", "url": rec.url}]
            wrapped = proxy_plugin.wrap_provider_profile(
                proxy_plugin.ProviderProfile(
                    name="deepseek-e2e",
                    api_mode="chat_completions",
                    base_url="http://model-api.test/v1",
                )
            )
            with patch("hermes_cli.config.load_config_readonly", return_value=_profile_config("primary", profiles)), \
                    patch("agent.secret_scope.get_secret_str", return_value=""):
                client = wrapped.build_client_kwargs_extras(base_url="http://model-api.test/v1")["http_client"]
            try:
                first = client.post("http://model-api.test/v1/chat/completions", json={"model": "m"})
                second = client.post("http://model-api.test/v1/chat/completions", json={"model": "m"})
                self.assertEqual(first.status_code, 503)
                self.assertEqual(second.status_code, 200)
                self.assertEqual(len(rec.events), 2)

                # Simulate proxy outage: must fail closed rather than falling back directly.
                rec.close()
                with self.assertRaises(httpx.HTTPError):
                    client.post("http://model-api.test/v1/chat/completions", json={"model": "m"}, timeout=2.0)
            finally:
                client.close()
        finally:
            try:
                rec.close()
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
