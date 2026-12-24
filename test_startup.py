import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import certifi
import httpx

import settings

GOOD = {"SLACK_BOT_TOKEN": "xoxb-1", "SLACK_APP_TOKEN": "xapp-1",
        "KIBANA_URL": "https://kibana.test", "KIBANA_API_KEY": "a2V5"}


class SettingsTest(unittest.IsolatedAsyncioTestCase):
    def test_problems(self):
        self.assertEqual(settings.problems(GOOD), [])
        self.assertEqual(len(settings.problems({})), 4)
        for name, value in [("SLACK_BOT_TOKEN", "xapp-1"), ("SLACK_APP_TOKEN", "xapp-your-app-token"),
                            ("KIBANA_URL", "kibana.test"), ("KIBANA_CA_CERT", "/nope.pem")]:
            found = settings.problems({**GOOD, name: value})
            self.assertEqual([p.split(":")[0] for p in found], [name])

    def test_private_ca_is_added(self):
        bundle = certifi.where()
        base = len(settings.tls_context({}).get_ca_certs())
        self.assertGreater(base, 50)
        with open(bundle, encoding="utf-8") as f:
            first = f.read().split("-----END CERTIFICATE-----")[0] + "-----END CERTIFICATE-----\n"
        with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as f:
            f.write(first)
        self.addCleanup(os.unlink, f.name)
        with patch.object(settings.certifi, "where", return_value=f.name):
            self.assertEqual(len(settings.tls_context({}).get_ca_certs()), 1)
            self.assertEqual(len(settings.tls_context({"KIBANA_CA_CERT": bundle}).get_ca_certs()), base)

    async def test_check_kibana(self):
        api = AsyncMock()
        api.list_agents.return_value = [{"id": "ops"}]
        self.assertIn("✅", await settings.check_kibana(api, "ops"))
        self.assertIn("사용 가능한 agent: ops", await settings.check_kibana(api, "missing"))
        request = httpx.Request("GET", "https://kibana.test/secret")
        api.list_agents.side_effect = httpx.HTTPStatusError("x", request=request, response=httpx.Response(401, request=request))
        message = await settings.check_kibana(api, "ops")
        self.assertIn("인증 실패", message)
        self.assertNotIn("kibana.test", message)
