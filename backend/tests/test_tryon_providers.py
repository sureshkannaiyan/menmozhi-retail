import unittest
from unittest.mock import patch

from app.services import tryon_providers


class TryOnProviderConfigTests(unittest.TestCase):
    def test_default_provider_is_gpt_when_no_setting_exists(self):
        class EmptyDb:
            def scalar(self, query):
                return None
        self.assertEqual(tryon_providers.active_provider(EmptyDb()), "gpt")

    def test_only_known_providers_are_accepted(self):
        self.assertEqual(set(tryon_providers.PROVIDERS), {"gpt", "genlook", "pruna"})

    def test_provider_status_reports_presence_not_secret_values(self):
        with patch.object(tryon_providers.settings, "OPENAI_API_KEY", "test-openai-key"), \
             patch.object(tryon_providers.settings, "GENLOOK_API_KEY", ""), \
             patch.object(tryon_providers.settings, "PRUNA_API_KEY", "test-pruna-key"):
            self.assertTrue(tryon_providers.provider_is_configured("gpt"))
            self.assertFalse(tryon_providers.provider_is_configured("genlook"))
            self.assertTrue(tryon_providers.provider_is_configured("pruna"))
            status = tryon_providers.provider_details("pruna")
            self.assertNotIn("api_key", status)
            self.assertNotIn("test-pruna-key", str(status))


if __name__ == "__main__":
    unittest.main()
