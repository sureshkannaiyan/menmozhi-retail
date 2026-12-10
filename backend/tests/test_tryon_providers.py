import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from app.services import tryon_providers


class TryOnProviderConfigTests(unittest.TestCase):
    def test_default_provider_is_gpt_when_no_setting_exists(self):
        class EmptyDb:
            def scalar(self, query):
                return None
        self.assertEqual(tryon_providers.active_provider(EmptyDb()), "gpt")

    def test_only_known_providers_are_accepted(self):
        self.assertEqual(set(tryon_providers.PROVIDERS), {"gpt", "genlook", "pruna", "gemini_nano_banana_3"})

    def test_nano_banana_requires_a_google_cloud_service_account_json(self):
        info = {
            "type": "service_account",
            "project_id": "menmozhi-gemini-project",
            "client_email": "nano-banana@menmozhi-gemini-project.iam.gserviceaccount.com",
            "private_key": "-----BEGIN PRIVATE KEY-----\\ntest-key\\n-----END PRIVATE KEY-----",
        }
        parsed = tryon_providers._gemini_service_account_info(__import__("json").dumps(info))
        self.assertEqual(parsed["project_id"], "menmozhi-gemini-project")
        with self.assertRaisesRegex(ValueError, "service-account JSON"):
            tryon_providers._gemini_service_account_info("AIza-not-a-service-account-key")

    def test_dashboard_api_keys_are_encrypted_and_decrypted(self):
        key = Fernet.generate_key().decode("ascii")
        secret = "test-provider-api-key-123"
        with patch.object(tryon_providers.settings, "AI_CREDENTIALS_ENCRYPTION_KEY", key):
            encrypted = tryon_providers._encrypt_api_key(secret)
            self.assertNotEqual(encrypted, secret)
            self.assertNotIn(secret, encrypted)
            self.assertEqual(tryon_providers._decrypt_api_key(encrypted), secret)

    def test_dashboard_key_encryption_requires_a_dedicated_key(self):
        with patch.object(tryon_providers.settings, "AI_CREDENTIALS_ENCRYPTION_KEY", ""):
            with self.assertRaisesRegex(ValueError, "AI_CREDENTIALS_ENCRYPTION_KEY"):
                tryon_providers._encrypt_api_key("test-provider-api-key-123")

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
