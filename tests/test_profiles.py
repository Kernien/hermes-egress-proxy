import unittest

from proxy_profiles import add_profile, read_profiles, remove_profile, serialize_profiles


class ProxyProfileTests(unittest.TestCase):
    def test_legacy_url_is_exposed_as_default_profile(self) -> None:
        profiles, active = read_profiles({"model_proxy": {"url": "socks5://proxy.example:11743"}})
        self.assertEqual(serialize_profiles(profiles), [{"id": "default", "name": "Default", "url": "socks5://proxy.example:11743"}])
        self.assertEqual(active, "default")

    def test_add_profile_preserves_active_profile(self) -> None:
        config = {"model_proxy": {"profiles": [{"id": "home", "name": "Home", "url": "http://home.example:8080"}], "active_profile": "home"}}
        profiles, active = add_profile(config, "Office", "socks5://office.example:1080")
        self.assertEqual(active, "home")
        self.assertEqual([item.id for item in profiles], ["home", "office"])

    def test_plugin_settings_take_precedence_over_legacy_config(self) -> None:
        config = {
            "model_proxy": {"url": "http://legacy.example:8080"},
            "plugins": {"entries": {"hermes-egress-proxy": {"settings": {
                "active_profile": "office",
                "profiles": [{"id": "office", "name": "Office", "url": "socks5://office.example:1080"}],
            }}}},
        }
        profiles, active = read_profiles(config)
        self.assertEqual(profiles[0].url, "socks5://office.example:1080")
        self.assertEqual(active, "office")

    def test_rejects_credentials_and_duplicate_names(self) -> None:
        config = {"model_proxy": {"profiles": [{"id": "home", "name": "Home", "url": "http://home.example:8080"}]}}
        with self.assertRaisesRegex(ValueError, "credentials"):
            add_profile(config, "Office", "socks5://user:pass@office.example:1080")
        with self.assertRaisesRegex(ValueError, "already exists"):
            add_profile(config, "Home", "http://other.example:8080")

    def test_disabled_plugin_profile_has_no_active_route(self) -> None:
        profiles, active = read_profiles({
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
        })
        self.assertEqual([profile.id for profile in profiles], ["office"])
        self.assertIsNone(active)

    def test_remove_profile_clears_active_when_deleting_active(self) -> None:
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
        remaining, active = remove_profile(config, "office")
        self.assertEqual([p.id for p in remaining], ["home"])
        self.assertIsNone(active)
        with self.assertRaisesRegex(ValueError, "unknown"):
            remove_profile(config, "missing")
