import unittest
import os
import sys

# Add project root to path
sys.path.append(os.getcwd())


@unittest.skipUnless(sys.platform == "win32", "DPAPI tests require Windows")
class TestDPAPICrypto(unittest.TestCase):
    def test_encryption_decryption_flow(self):
        """Verify that data can be encrypted and decrypted correctly."""
        from backend.security.dpapi_store import encrypt_data, decrypt_data

        test_secret = "ukg_test_secret_12345"

        try:
            # Encrypt
            encrypted = encrypt_data(test_secret)
            self.assertIsNotNone(encrypted)
            self.assertNotEqual(encrypted, test_secret)

            # Decrypt
            decrypted = decrypt_data(encrypted)
            self.assertEqual(decrypted, test_secret)
            print("DPAPI Roundtrip: SUCCESS")
        except Exception as e:
            # If win32crypt is not available/working, this might fail on non-Windows
            # but we assume we are on Windows as per metadata.
            self.fail(f"DPAPI operation failed: {e}")

    def test_decryption_failure_safe(self):
        """Verify that invalid data fails loudly with DPAPIError."""
        from backend.security.dpapi_store import DPAPIError, decrypt_data

        with self.assertRaises(DPAPIError):
            decrypt_data("not-base64-and-not-encrypted")

    def test_empty_input_rejected(self):
        """Verify empty plaintext and ciphertext raise ValueError loudly."""
        from backend.security.dpapi_store import decrypt_data, encrypt_data

        with self.assertRaises(ValueError):
            encrypt_data("")
        with self.assertRaises(ValueError):
            decrypt_data("")

    def test_get_dpapi_status_is_secret_free_and_honest(self):
        """Verify status reports DPAPI and FIPS state honestly without entropy value."""
        from backend.security.dpapi_store import _DEFAULT_ENTROPY, get_dpapi_status

        status = get_dpapi_status()
        self.assertIn("available", status)
        self.assertIn("fips_status", status)
        fips = status["fips_status"]
        self.assertIsInstance(fips, dict)
        self.assertFalse(fips["provider_fips_validated"])
        self.assertFalse(fips["effective_fips_compliant"])
        self.assertNotIn(_DEFAULT_ENTROPY, repr(status))


if __name__ == "__main__":
    unittest.main()
