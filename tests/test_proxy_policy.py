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

    def test_wrap_provider_profile_preserves_subclass_and_skips_loopback(self) -> None:
        class CustomOpenRouter(proxy_plugin.ProviderProfile):
            def build_client_kwargs_extras(self, **context):
                return {"default_headers": {"X-Test": "1"}}

        original = CustomOpenRouter(
            name="openrouter-test",
            aliases=("or-test",),
            api_mode="chat_completions",
            env_vars=("OPENROUTER_API_KEY",),
            base_url="https://openrouter.ai/api/v1",
            auth_type="api_key",
        )
        wrapped = proxy_plugin.wrap_provider_profile(original)
        self.assertIsInstance(wrapped, CustomOpenRouter)
        self.assertIs(proxy_plugin.wrap_provider_profile(wrapped), wrapped)

        with patch.object(proxy_plugin, "_proxy_settings", return_value=("socks5://127.0.0.1:1", None)):
            remote_extras = wrapped.build_client_kwargs_extras(base_url="https://openrouter.ai/api/v1")
            local_extras = wrapped.build_client_kwargs_extras(base_url="http://127.0.0.1:1234/v1")
            localhost_extras = wrapped.build_client_kwargs_extras(base_url="http://localhost:11434/v1")
        try:
            self.assertEqual(remote_extras["default_headers"], {"X-Test": "1"})
            self.assertIn("http_client", remote_extras)
            self.assertFalse(remote_extras["http_client"]._trust_env)
            self.assertNotIn("http_client", local_extras)
            self.assertNotIn("http_client", localhost_extras)
        finally:
            remote_extras["http_client"].close()

    def test_register_supported_providers_wraps_openai_modes_and_skips_excluded(self) -> None:
        sample = [
            proxy_plugin.ProviderProfile(name="openrouter", api_mode="chat_completions", base_url="https://openrouter.ai/api/v1"),
            proxy_plugin.ProviderProfile(name="xai", api_mode="codex_responses", base_url="https://api.x.ai/v1"),
            proxy_plugin.ProviderProfile(name="lmstudio", api_mode="chat_completions", base_url="http://127.0.0.1:1234/v1"),
            proxy_plugin.ProviderProfile(name="anthropic", api_mode="anthropic_messages", base_url="https://api.anthropic.com"),
            proxy_plugin.ProviderProfile(name="bedrock", api_mode="bedrock_converse", base_url=""),
        ]
        registered: list[proxy_plugin.ProviderProfile] = []
        with patch.object(proxy_plugin, "list_providers", return_value=sample), \
                patch.object(proxy_plugin, "register_provider", side_effect=registered.append):
            proxy_plugin._register_supported_providers()
        names = [p.name for p in registered]
        self.assertIn("openrouter", names)
        self.assertIn("xai", names)
        self.assertIn("openai-codex", names)
        self.assertIn("gemini", names)
        self.assertNotIn("lmstudio", names)
        self.assertNotIn("anthropic", names)
        self.assertNotIn("bedrock", names)

    def test_direct_caller_http_client_is_rejected_when_proxy_enabled(self) -> None:
        direct_client = proxy_plugin.httpx.Client()
        try:
            class DirectClientProvider(proxy_plugin.ProviderProfile):
                def build_client_kwargs_extras(self, **context):
                    return {"http_client": direct_client}

            wrapped = proxy_plugin.wrap_provider_profile(
                DirectClientProvider(name="direct-test", api_mode="chat_completions", base_url="https://api.example.com/v1")
            )
            config = {
                "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                    "enabled": True,
                    "active_profile": "office",
                    "profiles": [{"id": "office", "name": "Office", "url": "socks5://127.0.0.1:1080"}],
                }}}}
            }
            with patch("hermes_cli.config.load_config_readonly", return_value=config), \
                    patch("agent.secret_scope.get_secret_str", return_value=""):
                with self.assertRaisesRegex(ValueError, "unverified or stale http_client"):
                    wrapped.build_client_kwargs_extras(base_url="https://api.example.com/v1")
        finally:
            direct_client.close()

    def test_plugin_bound_client_accepted_and_stale_profile_or_url_rejected(self) -> None:
        bound_office = proxy_plugin.build_proxy_http_client("socks5://127.0.0.1:1080", None, profile_id="office")
        bound_async = proxy_plugin.build_proxy_http_client("socks5://127.0.0.1:1080", None, profile_id="office", is_async=True)
        try:
            self.assertTrue(proxy_plugin.is_bound_proxy_client(bound_office, profile_id="office", proxy_url="socks5://127.0.0.1:1080"))
            self.assertTrue(proxy_plugin.is_bound_proxy_client(bound_async, profile_id="office", proxy_url="socks5://127.0.0.1:1080"))
            self.assertFalse(proxy_plugin.is_bound_proxy_client(bound_office, profile_id="home", proxy_url="socks5://127.0.0.1:1080"))
            self.assertFalse(proxy_plugin.is_bound_proxy_client(bound_office, profile_id="office", proxy_url="socks5://127.0.0.1:1081"))

            class ReuseProvider(proxy_plugin.ProviderProfile):
                def build_client_kwargs_extras(self, **context):
                    return {"http_client": bound_office}

            wrapped = proxy_plugin.wrap_provider_profile(
                ReuseProvider(name="reuse-test", api_mode="chat_completions", base_url="https://api.example.com/v1")
            )
            office_cfg = {
                "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                    "enabled": True,
                    "active_profile": "office",
                    "profiles": [
                        {"id": "office", "name": "Office", "url": "socks5://127.0.0.1:1080"},
                        {"id": "home", "name": "Home", "url": "socks5://127.0.0.1:1081"},
                    ],
                }}}}
            }
            home_cfg = {
                "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                    "enabled": True,
                    "active_profile": "home",
                    "profiles": [
                        {"id": "office", "name": "Office", "url": "socks5://127.0.0.1:1080"},
                        {"id": "home", "name": "Home", "url": "socks5://127.0.0.1:1081"},
                    ],
                }}}}
            }
            with patch("hermes_cli.config.load_config_readonly", return_value=office_cfg), \
                    patch("agent.secret_scope.get_secret_str", return_value=""):
                extras = wrapped.build_client_kwargs_extras(base_url="https://api.example.com/v1")
                self.assertIs(extras["http_client"], bound_office)
            with patch("hermes_cli.config.load_config_readonly", return_value=home_cfg), \
                    patch("agent.secret_scope.get_secret_str", return_value=""):
                with self.assertRaisesRegex(ValueError, "unverified or stale http_client"):
                    wrapped.build_client_kwargs_extras(base_url="https://api.example.com/v1")
        finally:
            bound_office.close()
            import asyncio
            asyncio.run(bound_async.aclose())

    def test_proxy_construction_failure_raises_safe_error_without_secret_leak(self) -> None:
        with patch.object(proxy_plugin.httpx, "Client", side_effect=RuntimeError("boom super-secret-pass")):
            with self.assertRaises(ValueError) as ctx:
                proxy_plugin.build_proxy_http_client("socks5://127.0.0.1:1080", ("user", "super-secret-pass"), profile_id="office")
        self.assertNotIn("super-secret-pass", str(ctx.exception))

    def test_forged_attribute_and_closed_client_are_rejected(self) -> None:
        forged = proxy_plugin.httpx.Client(trust_env=False)
        forged._hermes_egress_proxy_binding = ("office", "socks5://127.0.0.1:1080")  # type: ignore[attr-defined]
        bound_sync = proxy_plugin.build_proxy_http_client("socks5://127.0.0.1:1080", None, profile_id="office")
        bound_async = proxy_plugin.build_proxy_http_client("socks5://127.0.0.1:1080", None, profile_id="office", is_async=True)
        try:
            self.assertFalse(proxy_plugin.is_bound_proxy_client(forged, profile_id="office", proxy_url="socks5://127.0.0.1:1080"))
            self.assertTrue(proxy_plugin.is_bound_proxy_client(bound_sync, profile_id="office", proxy_url="socks5://127.0.0.1:1080"))
            bound_sync.close()
            self.assertFalse(proxy_plugin.is_bound_proxy_client(bound_sync, profile_id="office", proxy_url="socks5://127.0.0.1:1080"))
            import asyncio
            asyncio.run(bound_async.aclose())
            self.assertFalse(proxy_plugin.is_bound_proxy_client(bound_async, profile_id="office", proxy_url="socks5://127.0.0.1:1080"))
        finally:
            forged.close()
            if not bound_sync.is_closed:
                bound_sync.close()

    def test_wrap_provider_profile_supports_slots_and_frozen_dataclass(self) -> None:
        from dataclasses import dataclass

        @dataclass(frozen=True, slots=True)
        class FrozenSlottedProfile:
            name: str
            api_mode: str = "chat_completions"
            base_url: str = "https://api.example.com/v1"

            def build_client_kwargs_extras(self, **context):
                return {"default_headers": {"X-Slot": "yes"}}

        original = FrozenSlottedProfile(name="slotted-provider")
        wrapped = proxy_plugin.wrap_provider_profile(original)  # type: ignore[arg-type]
        self.assertIsInstance(wrapped, FrozenSlottedProfile)
        self.assertEqual(wrapped.name, "slotted-provider")
        with patch.object(proxy_plugin, "_proxy_settings", return_value=("socks5://127.0.0.1:1080", None)):
            extras = wrapped.build_client_kwargs_extras(base_url="https://api.example.com/v1")
        try:
            self.assertEqual(extras["default_headers"], {"X-Slot": "yes"})
            self.assertIn("http_client", extras)
        finally:
            extras["http_client"].close()

    def test_repeated_register_supported_providers_is_idempotent(self) -> None:
        registry: dict[str, proxy_plugin.ProviderProfile] = {
            "openrouter": proxy_plugin.ProviderProfile(name="openrouter", api_mode="chat_completions", base_url="https://openrouter.ai/api/v1"),
            "openai-codex": proxy_plugin.ProviderProfile(name="openai-codex", api_mode="codex_responses", base_url="https://chatgpt.com/backend-api/codex"),
            "gemini": proxy_plugin.ProviderProfile(name="gemini", api_mode="chat_completions", base_url="https://generativelanguage.googleapis.com/v1beta"),
        }
        calls: list[str] = []

        def fake_register(profile: proxy_plugin.ProviderProfile) -> None:
            calls.append(profile.name)
            registry[profile.name] = profile

        with patch.object(proxy_plugin, "list_providers", side_effect=lambda: list(registry.values())), \
                patch.object(proxy_plugin, "register_provider", side_effect=fake_register):
            proxy_plugin._register_supported_providers()
            first_pass = list(calls)
            proxy_plugin._register_supported_providers()
        self.assertEqual(sorted(first_pass), ["gemini", "openai-codex", "openrouter"])
        self.assertEqual(calls, first_pass)


if __name__ == "__main__":
    unittest.main()
