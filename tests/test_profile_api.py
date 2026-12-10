import unittest
from unittest.mock import patch

from dashboard import plugin_api


class ProxyProfileApiTests(unittest.TestCase):
    def test_lists_legacy_profile_without_credentials(self) -> None:
        with patch.object(plugin_api, "load_config_readonly", return_value={"model_proxy": {"url": "socks5://proxy.example:11743"}}):
            self.assertEqual(
                plugin_api.proxies(),
                {"profiles": [{"id": "default", "name": "Default", "url": "socks5://proxy.example:11743"}], "active_profile": "default"},
            )

