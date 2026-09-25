"""Twitch credentials never enter ordinary settings or a plaintext backup."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_credentials import CredentialStore, CredentialError


def protect(data):
    return b'ENC:' + data[::-1]


def unprotect(data):
    if not data.startswith(b'ENC:'):
        raise ValueError('Invalid protected data')
    return data[4:][::-1]


TOKENS = {
    'access_token': 'ACCESS_CANARY',
    'refresh_token': 'REFRESH_CANARY',
    'expires_at': 1730000000,
    'scopes': ['bits:read'],
    'client_id': 'public-id',
    'broadcaster_id': '42',
    'login': 'owner',
}


class CredentialStoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / 'twitch_credentials.bin'
        self.store = CredentialStore(self.path, protect=protect, unprotect=unprotect)

    def test_round_trip_encrypted_only(self):
        self.assertIsNone(self.store.load())
        self.store.save(TOKENS)
        ciphertext = self.path.read_bytes()
        self.assertNotIn(b'ACCESS_CANARY', ciphertext)
        self.assertNotIn(b'REFRESH_CANARY', ciphertext)
        self.assertEqual(self.store.load(), TOKENS)
        self.assertFalse(self.path.with_suffix('.bin.tmp').exists())

    def test_rejects_unexpected_fields_and_invalid_types(self):
        with self.assertRaises(CredentialError):
            self.store.save({**TOKENS, 'client_secret': 'never'})
        with self.assertRaises(CredentialError):
            self.store.save({**TOKENS, 'scopes': 'bits:read'})
        with self.assertRaises(CredentialError):
            self.store.save({**TOKENS, 'refresh_token': ''})
        self.assertFalse(self.path.exists())

    def test_corrupt_blob_fails_closed_without_overwriting_it(self):
        self.path.write_bytes(b'broken-encrypted-file')
        with self.assertRaises(CredentialError):
            self.store.load()
        self.assertEqual(self.path.read_bytes(), b'broken-encrypted-file')

    def test_failed_atomic_replace_preserves_original_file(self):
        self.store.save(TOKENS)
        original = self.path.read_bytes()
        with patch('twitch_credentials.os.replace', side_effect=OSError('simulated write failure')):
            with self.assertRaises(CredentialError):
                self.store.save({**TOKENS, 'refresh_token': 'ROTATED_TOKEN'})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.store.load(), TOKENS)
        self.assertFalse(self.path.with_suffix('.bin.tmp').exists())

    def test_clear_removes_credentials(self):
        self.store.save(TOKENS)
        self.store.clear()
        self.assertFalse(self.path.exists())
        self.assertIsNone(self.store.load())

    def test_no_plaintext_fallback_when_windows_protection_missing(self):
        store = CredentialStore(self.path, protect=None, unprotect=None)
        with self.assertRaises(CredentialError):
            store.save(TOKENS)
        self.assertFalse(self.path.exists())


if __name__ == '__main__':
    unittest.main()
