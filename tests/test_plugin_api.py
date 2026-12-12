from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

import dashboard.plugin_api as plugin_api


class PluginApiTests(unittest.TestCase):
    def setUp(self) -> None:
        plugin_api._PENDING_RESTART = False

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
                patch.object(plugin_api, "load_config_readonly", side_effect=lambda: config), \
                patch.object(plugin_api, "save_config") as save_config:
            payload = plugin_api.select_proxy({"profile_id": "home"})

        self.assertEqual(payload["active_profile"], "home")
        self.assertTrue(payload["saved"])
        self.assertFalse(payload["applied"])
        self.assertTrue(payload["restart_required"])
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
                patch.object(plugin_api, "load_config_readonly", side_effect=lambda: config), \
                patch.object(plugin_api, "save_config") as save_config:
            payload = plugin_api.disable_proxy()

        self.assertEqual(payload["status"], "disabled")
        self.assertTrue(payload["saved"])
        self.assertFalse(payload["applied"])
        self.assertTrue(payload["restart_required"])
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

    def test_outdated_helper_binary_reports_unavailable_update_required(self) -> None:
        manager = SimpleNamespace(snapshot=lambda: SimpleNamespace(
            status="inactive", message="inactive", pid=None,
        ))
        with patch.object(plugin_api, "_HELPER_MANAGER", manager), \
                patch.object(plugin_api.sys, "platform", "win32"), \
                patch.object(plugin_api.Path, "is_file", return_value=True), \
                patch.object(plugin_api, "verify_artifact", side_effect=ValueError("checksum mismatch")):
            payload = plugin_api.helper_status()
        self.assertEqual(payload["status"], "unavailable")
        self.assertIn("update", payload["reason"])

    def test_create_proxy_persists_profile_without_credentials(self) -> None:
        config = {"plugins": {"entries": {"hermes-egress-proxy": {"settings": {"enabled": True, "profiles": []}}}}}
        with patch.object(plugin_api, "load_config", return_value=config), \
                patch.object(plugin_api, "load_config_readonly", side_effect=lambda: config), \
                patch.object(plugin_api, "save_config") as save_config:
            payload = plugin_api.create_proxy({"name": "Office", "url": "socks5://proxy.example:1080"})
        self.assertEqual(payload["active_profile"], "office")
        self.assertTrue(payload["saved"])
        self.assertFalse(payload["applied"])
        self.assertTrue(payload["restart_required"])
        saved = save_config.call_args.args[0]["plugins"]["entries"]["hermes-egress-proxy"]["settings"]
        self.assertEqual(saved["profiles"], [{"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"}])
        self.assertNotIn("credentials", saved)

    def test_delete_proxy_removes_profile_and_disables_if_active(self) -> None:
        stopped = []
        manager = SimpleNamespace(
            snapshot=lambda: SimpleNamespace(status="active", message="running", pid=321),
            stop=lambda: stopped.append(True) or SimpleNamespace(status="inactive", message="stopped", pid=None),
        )
        config = {
            "plugins": {
                "entries": {
                    "hermes-egress-proxy": {
                        "settings": {
                            "enabled": True,
                            "active_profile": "office",
                            "profiles": [
                                {"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"},
                                {"id": "home", "name": "Home", "url": "http://127.0.0.1:8080"},
                            ],
                        }
                    }
                }
            }
        }
        with patch.object(plugin_api, "_HELPER_MANAGER", manager), \
                patch.object(plugin_api, "load_config", return_value=config), \
                patch.object(plugin_api, "load_config_readonly", side_effect=lambda: config), \
                patch.object(plugin_api, "save_config") as save_config:
            payload = plugin_api.delete_proxy("office")
        self.assertEqual(stopped, [True])
        self.assertIsNone(payload["active_profile"])
        self.assertTrue(payload["saved"])
        self.assertFalse(payload["applied"])
        self.assertTrue(payload["restart_required"])
        self.assertEqual([p["id"] for p in payload["profiles"]], ["home"])
        saved = save_config.call_args.args[0]["plugins"]["entries"]["hermes-egress-proxy"]["settings"]
        self.assertFalse(saved["enabled"])
        self.assertEqual(saved["active_profile"], "")

    def test_create_and_delete_fail_when_read_back_does_not_confirm_write(self) -> None:
        empty_on_disk = {"plugins": {"entries": {"hermes-egress-proxy": {"settings": {"enabled": True, "profiles": []}}}}}
        working_create = {"plugins": {"entries": {"hermes-egress-proxy": {"settings": {"enabled": True, "profiles": []}}}}}
        with patch.object(plugin_api, "load_config", return_value=working_create), \
                patch.object(plugin_api, "load_config_readonly", return_value=empty_on_disk), \
                patch.object(plugin_api, "save_config"):
            with self.assertRaisesRegex(Exception, "not persisted"):
                plugin_api.create_proxy({"name": "Office", "url": "socks5://proxy.example:1080"})

        still_present = {
            "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                "enabled": True,
                "active_profile": "office",
                "profiles": [{"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"}],
            }}}}
        }
        working_delete = {
            "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                "enabled": True,
                "active_profile": "office",
                "profiles": [{"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"}],
            }}}}
        }
        with patch.object(plugin_api, "load_config", return_value=working_delete), \
                patch.object(plugin_api, "load_config_readonly", return_value=still_present), \
                patch.object(plugin_api, "save_config"):
            with self.assertRaisesRegex(Exception, "not persisted"):
                plugin_api.delete_proxy("office")

    def test_status_reports_saved_vs_applied_restart_required(self) -> None:
        config = {
            "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                "enabled": False,
                "active_profile": "",
                "profiles": [{"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"}],
            }}}}
        }
        applied = plugin_api._RouteState(enabled=True, active_profile="office", url="socks5://proxy.example:1080")
        with patch.object(plugin_api, "_APPLIED_STATE", applied), \
                patch.object(plugin_api, "load_config_readonly", return_value=config):
            payload = plugin_api.status()
        self.assertEqual(payload["status"], "disabled")
        self.assertEqual(payload["saved"], {"enabled": False, "active_profile": None})
        self.assertEqual(payload["applied"], {"enabled": True, "active_profile": "office"})
        self.assertTrue(payload["restart_required"])

    def test_disable_proxy_stops_active_helper_on_backend(self) -> None:
        stopped = []
        manager = SimpleNamespace(
            snapshot=lambda: SimpleNamespace(status="active", message="running", pid=999),
            stop=lambda: stopped.append(True) or SimpleNamespace(status="inactive", message="stopped", pid=None),
        )
        config = {
            "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                "enabled": True,
                "active_profile": "office",
                "profiles": [{"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"}],
            }}}}
        }
        with patch.object(plugin_api, "_HELPER_MANAGER", manager), \
                patch.object(plugin_api, "load_config", return_value=config), \
                patch.object(plugin_api, "load_config_readonly", side_effect=lambda: config), \
                patch.object(plugin_api, "save_config"):
            payload = plugin_api.disable_proxy()
        self.assertEqual(stopped, [True])
        self.assertEqual(payload["status"], "disabled")
        self.assertFalse(payload["applied"])

    def test_select_and_disable_fail_when_read_back_does_not_confirm_write(self) -> None:
        stale_on_disk = {
            "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                "enabled": True,
                "active_profile": "office",
                "profiles": [
                    {"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"},
                    {"id": "home", "name": "Home", "url": "http://127.0.0.1:8080"},
                ],
            }}}}
        }
        working_copy = {
            "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                "enabled": True,
                "active_profile": "office",
                "profiles": [
                    {"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"},
                    {"id": "home", "name": "Home", "url": "http://127.0.0.1:8080"},
                ],
            }}}}
        }
        with patch.object(plugin_api, "load_config", return_value=working_copy), \
                patch.object(plugin_api, "load_config_readonly", return_value=stale_on_disk), \
                patch.object(plugin_api, "save_config"):
            with self.assertRaisesRegex(Exception, "not persisted"):
                plugin_api.select_proxy({"profile_id": "home"})
        with patch.object(plugin_api, "load_config", return_value=working_copy), \
                patch.object(plugin_api, "load_config_readonly", return_value=stale_on_disk), \
                patch.object(plugin_api, "save_config"):
            with self.assertRaisesRegex(Exception, "not persisted"):
                plugin_api.disable_proxy()

    def test_status_reports_applied_after_clean_restart_and_null_while_pending_restart(self) -> None:
        config = {
            "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                "enabled": True,
                "active_profile": "office",
                "profiles": [{"id": "office", "name": "Office", "url": "socks5://proxy.example:1080"}],
            }}}}
        }
        applied = plugin_api._RouteState(enabled=True, active_profile="office", url="socks5://proxy.example:1080")
        with patch.object(plugin_api, "_APPLIED_STATE", applied), \
                patch.object(plugin_api, "load_config_readonly", return_value=config), \
                patch.object(plugin_api, "_probe", return_value=plugin_api._Probe("reachable", "US", 42)):
            clean = plugin_api.status()
            self.assertFalse(clean["restart_required"])
            self.assertEqual(clean["applied"], {"enabled": True, "active_profile": "office"})

            plugin_api._PENDING_RESTART = True
            pending = plugin_api.status()
            self.assertTrue(pending["restart_required"])
            self.assertIsNone(pending["applied"])


if __name__ == "__main__":
    unittest.main()
