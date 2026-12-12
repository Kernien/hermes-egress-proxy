from __future__ import annotations

import importlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


PLUGIN_ROOT = str(Path(__file__).resolve().parents[1])
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)

proxy_plugin = importlib.import_module("__init__")
proxy_api = importlib.import_module("dashboard.plugin_api")


class ProxyPolicyTests(unittest.TestCase):
    def test_probe_states_for_disabled_invalid_and_unreachable(self) -> None:
        self.assertEqual(proxy_api._probe("").status, "disabled")
        self.assertEqual(proxy_api._probe("ftp://proxy.invalid:3128").status, "invalid")
        self.assertEqual(proxy_api._probe("socks5://127.0.0.1:1").status, "unreachable")

    def test_fallback_configuration_is_rejected(self) -> None:
        with patch("hermes_cli.config.load_config_readonly", return_value={"fallback_model": "other"}):
            with self.assertRaisesRegex(ValueError, "fallback"):
                proxy_plugin._proxy_settings()

    def test_unreachable_provider_client_fails_closed(self) -> None:
        with patch.object(proxy_plugin, "_proxy_settings", return_value=("socks5://127.0.0.1:1", None)):
            profile = proxy_plugin.CodexProxyProfile(
                name="test", aliases=(), api_mode="codex_responses", env_vars=(),
                base_url="https://chatgpt.com/backend-api/codex", auth_type="oauth_external",
            )
            client = profile.build_client_kwargs_extras()["http_client"]
            try:
                self.assertFalse(client._trust_env)
                with self.assertRaises(Exception):
                    client.get("https://www.cloudflare.com/cdn-cgi/trace", timeout=2)
            finally:
                client.close()

    def test_credentials_are_bound_to_the_exact_provider_url(self) -> None:
        url_a = "socks5://proxy-a.invalid:11743"
        url_b = "socks5://proxy-b.invalid:11743"
        secret = json.dumps({"url": url_a, "username": "user-a", "password": "pass-a"})
        with patch("hermes_cli.config.load_config_readonly", return_value={"model_proxy": {"url": url_a}}), \
                patch("agent.secret_scope.get_secret_str", return_value=secret):
            self.assertEqual(proxy_plugin._proxy_settings(), (url_a, ("user-a", "pass-a")))
        with patch("hermes_cli.config.load_config_readonly", return_value={"model_proxy": {"url": url_b}}), \
                patch("agent.secret_scope.get_secret_str", return_value=secret):
            self.assertEqual(proxy_plugin._proxy_settings(), (url_b, None))

    def test_probe_credentials_are_not_reused_for_another_url(self) -> None:
        url_a = "socks5://proxy-a.invalid:11743"
        url_b = "socks5://proxy-b.invalid:11743"
        secret = '{"url":"' + url_a + '","username":"user-a","password":"pass-a"}'
        with patch.object(proxy_api, "get_secret_str", return_value=secret):
            self.assertEqual(proxy_api._auth(url_a, "socks5", "proxy-a.invalid"), ("user-a", "pass-a"))
            self.assertIsNone(proxy_api._auth(url_b, "socks5", "proxy-b.invalid"))

    def test_profile_credential_json_is_bound_to_url(self) -> None:
        url_a = "socks5://proxy-a.invalid:11743"
        url_b = "socks5://proxy-b.invalid:11743"
        secret = json.dumps({"profiles": {
            "home": {"url": url_a, "username": "user-a", "password": "pass-a"},
            "office": {"url": url_b, "username": "user-b", "password": "pass-b"},
        }})
        with patch("hermes_cli.config.load_config_readonly", return_value={"model_proxy": {"url": url_a}}), \
                patch("agent.secret_scope.get_secret_str", return_value=secret):
            self.assertEqual(proxy_plugin._proxy_settings(), (url_a, ("user-a", "pass-a")))

    def test_new_provider_client_does_not_mutate_old_client(self) -> None:
        first_url = "socks5://127.0.0.1:1"
        second_url = "socks5://127.0.0.1:2"
        profile = proxy_plugin.CodexProxyProfile(
            name="test", aliases=(), api_mode="codex_responses", env_vars=(),
            base_url="https://chatgpt.com/backend-api/codex", auth_type="oauth_external",
        )
        with patch.object(proxy_plugin, "_proxy_settings", side_effect=[(first_url, None), (second_url, None)]):
            first = profile.build_client_kwargs_extras()["http_client"]
            second = profile.build_client_kwargs_extras()["http_client"]
        try:
            self.assertIsNot(first, second)
            self.assertFalse(first._trust_env)
            self.assertFalse(second._trust_env)
        finally:
            first.close()
            second.close()

    def test_profile_routes_and_credentials_are_isolated(self) -> None:
        url_a = "socks5://profile-a.invalid:11743"
        url_b = "socks5://profile-b.invalid:11743"
        configs = [
            {"model_proxy": {"url": url_a}},
            {"model_proxy": {"url": url_b}},
        ]
        secrets = [
            json.dumps({"url": url_a, "username": "user-a", "password": "pass-a"}),
            json.dumps({"url": url_b, "username": "user-b", "password": "pass-b"}),
        ]
        with patch("hermes_cli.config.load_config_readonly", side_effect=configs), \
                patch("agent.secret_scope.get_secret_str", side_effect=secrets):
            self.assertEqual(proxy_plugin._proxy_settings(), (url_a, ("user-a", "pass-a")))
            self.assertEqual(proxy_plugin._proxy_settings(), (url_b, ("user-b", "pass-b")))

    def test_disabled_plugin_skips_proxy_and_fallback_rejection(self) -> None:
        config = {
            "fallback_model": "other",
            "plugins": {
                "entries": {
                    "hermes-egress-proxy": {
                        "settings": {
                            "enabled": False,
                            "active_profile": "office",
                            "profiles": [{"id": "office", "name": "Office", "url": "socks5://proxy.invalid:1080"}],
                        }
                    }
                }
            },
        }
        with patch("hermes_cli.config.load_config_readonly", return_value=config):
            self.assertEqual(proxy_plugin._proxy_settings(), ("", None))

    def test_plaintext_http_credentials_require_loopback(self) -> None:
        url = "http://remote-proxy.invalid:8080"
        secret = json.dumps({"url": url, "username": "user", "password": "secret"})
        with patch("hermes_cli.config.load_config_readonly", return_value={"model_proxy": {"url": url}}), \
                patch("agent.secret_scope.get_secret_str", return_value=secret):
            with self.assertRaisesRegex(ValueError, "HTTPS or a local tunnel"):
                proxy_plugin._proxy_settings()


if __name__ == "__main__":
    unittest.main()
