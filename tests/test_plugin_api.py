from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

import dashboard.plugin_api as plugin_api


class PluginApiTests(unittest.TestCase):
    def _manifest_absent(self):
        original_is_file = plugin_api.Path.is_file
        return patch.object(
            plugin_api.Path,
            "is_file",
            autospec=True,
            side_effect=lambda path: (
                False if path.name == "release-manifest.json" else original_is_file(path)
            ),
        )

    def test_starting_helper_does_not_claim_process_coverage(self) -> None:
        manager = SimpleNamespace(snapshot=lambda: SimpleNamespace(
            status="starting", message="waiting", pid=None,
        ))
        with patch.object(plugin_api, "_HELPER_MANAGER", manager):
            payload = plugin_api.helper_status()
        self.assertEqual(payload["status"], "starting")
        self.assertEqual(payload["protection_mode"], "provider")

    def test_active_helper_claims_process_coverage(self) -> None:
        manager = SimpleNamespace(snapshot=lambda: SimpleNamespace(
            status="active", message="redirect helper active", pid=123,
        ))
        with patch.object(plugin_api, "_HELPER_MANAGER", manager):
            payload = plugin_api.helper_status()
        self.assertEqual(payload["status"], "active")
        self.assertEqual(payload["protection_mode"], "provider+helper")

    def test_helper_release_is_explicitly_unavailable_without_pinned_manifest(self) -> None:
        with self._manifest_absent():
            payload = plugin_api.helper_release()
        self.assertEqual(payload["status"], "unavailable")
        self.assertNotIn("download_url", payload)

    def test_helper_download_requires_pinned_manifest(self) -> None:
        with self._manifest_absent():
            with self.assertRaisesRegex(Exception, "no pinned helper release"):
                plugin_api.download_helper()

    def test_helper_enable_is_fail_closed_without_release_manifest(self) -> None:
        with self._manifest_absent(), \
                patch.object(plugin_api.sys, "platform", "win32"), \
                patch.object(plugin_api, "_configured_url", return_value="socks5://proxy.invalid:11743"), \
                patch.object(plugin_api, "_auth", return_value=None), \
                patch.object(plugin_api, "_proxy"), \
                patch.object(plugin_api._HELPER_MANAGER, "start") as start:
            with self.assertRaisesRegex(Exception, "could not be started"):
                plugin_api.start_helper()
        start.assert_not_called()

    def test_select_proxy_persists_active_profile_without_credentials(self) -> None:
        config = {
            "model_proxy": {
                "profiles": [
                    {"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"},
                    {"id": "home", "name": "Home", "url": "http://proxy.example:8080"},
                ],
                "active_profile": "office",
            }
        }
        with patch.object(plugin_api, "load_config", return_value=config), \
                patch.object(plugin_api, "save_config") as save_config:
            payload = plugin_api.select_proxy({"profile_id": "home"})

        self.assertEqual(payload, {"active_profile": "home", "restart_required": True})
        saved = save_config.call_args.args[0]
        settings = saved["plugins"]["entries"]["hermes-egress-proxy"]["settings"]
        self.assertEqual(settings["active_profile"], "home")
        self.assertTrue(settings["enabled"])
        self.assertEqual(settings["profiles"][1]["id"], "home")
        self.assertNotIn("credentials", settings)

    def test_disable_proxy_clears_active_profile_without_deleting_profiles(self) -> None:
        config = {
            "model_proxy": {
                "profiles": [
                    {"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"},
                ],
                "active_profile": "office",
            }
        }
        with patch.object(plugin_api, "load_config", return_value=config), \
                patch.object(plugin_api, "save_config") as save_config:
            payload = plugin_api.disable_proxy()

        self.assertEqual(payload, {"status": "disabled", "restart_required": True})
        saved = save_config.call_args.args[0]
        settings = saved["plugins"]["entries"]["hermes-egress-proxy"]["settings"]
        self.assertEqual(settings["active_profile"], "")
        self.assertFalse(settings["enabled"])
        self.assertEqual(settings["profiles"][0]["id"], "office")

    def test_disabled_proxy_status_does_not_probe_a_saved_profile(self) -> None:
        config = {
            "plugins": {
                "entries": {
                    "hermes-egress-proxy": {
                        "settings": {
                            "enabled": False,
                            "profiles": [
                                {"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"},
                            ],
                            "active_profile": "office",
                        }
                    }
                }
            }
        }
        with patch.object(plugin_api, "load_config_readonly", return_value=config), \
                patch.object(plugin_api, "_probe", wraps=plugin_api._probe) as probe:
            payload = plugin_api.status()

        self.assertEqual(payload["status"], "disabled")
        probe.assert_called_once_with("")


if __name__ == "__main__":
    unittest.main()
