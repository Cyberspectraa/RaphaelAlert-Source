"""Offline public-client Twitch OAuth contracts; all token strings are fake fixtures."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_credentials import CredentialStore, CredentialError
from twitch_auth import TwitchAuth, TwitchAuthError, OAuthHTTPError, HTTPSJSONClient, load_public_client_id


class MemoryStore:
    def __init__(self): self.value = None; self.fail_save = False
    def load(self): return dict(self.value) if self.value else None
    def save(self, value):
        if self.fail_save: raise CredentialError('Simulated protected storage failure')
        self.value = dict(value)
    def clear(self): self.value = None


class FakeHTTP:
    def __init__(self): self.forms = []; self.responses = []; self.validations = []; self.headers = []
    def post_form(self, url, data, timeout=10):
        self.forms.append((url, dict(data)))
        response = self.responses.pop(0)
        if isinstance(response, Exception): raise response
        return response
    def get_json(self, url, headers=None, timeout=10):
        self.headers.append(dict(headers or {}))
        response = self.validations.pop(0)
        if isinstance(response, Exception): raise response
        return response


FLOW = dict(device_code='FAKE_DEVICE', user_code='TESTCODE',
            verification_uri='https://www.twitch.tv/activate', interval=5, expires_in=1800)
VALID = dict(client_id='public-id', user_id='42', login='owner',
             scopes=['moderator:read:followers'], expires_in=3600)
PAIR = dict(access_token='ACCESS_FAKE', refresh_token='REFRESH_FAKE',
            expires_in=14400, scope=['moderator:read:followers'], token_type='bearer')


class TwitchAuthTests(unittest.TestCase):
    def setUp(self):
        self.http = FakeHTTP(); self.store = MemoryStore()
        self.auth = TwitchAuth('public-id', self.http, self.store, clock=lambda: 1000.)

    def test_device_start_is_public_client_and_uses_twitch_scopes_field(self):
        self.http.responses.append(FLOW)
        flow = self.auth.begin_device_flow(('moderator:read:followers',))
        self.assertEqual(flow['user_code'], 'TESTCODE')
        url, data = self.http.forms[0]
        self.assertEqual(url, 'https://id.twitch.tv/oauth2/device')
        self.assertEqual(data, {'client_id':'public-id', 'scopes':'moderator:read:followers'})
        self.assertNotIn('client_secret', data)

    def test_authorization_waits_interval_then_validates_before_persisting(self):
        self.http.responses.extend([FLOW, OAuthHTTPError(400, 'authorization_pending'), PAIR])
        self.http.validations.append(VALID)
        flow = self.auth.begin_device_flow(('moderator:read:followers',))
        class Waiter:
            def __init__(self): self.calls = []
            def is_set(self): return False
            def wait(self, seconds): self.calls.append(seconds); return False
        waiter = Waiter()
        tokens = self.auth.poll_device_flow(flow, waiter)
        self.assertEqual(waiter.calls, [5, 5])
        self.assertEqual(tokens['broadcaster_id'], '42')
        self.assertEqual(self.store.load()['refresh_token'], 'REFRESH_FAKE')
        self.assertEqual(self.http.forms[-1][1]['grant_type'], 'urn:ietf:params:oauth:grant-type:device_code')
        self.assertEqual(self.http.headers[-1]['Authorization'], 'OAuth ACCESS_FAKE')
        self.assertTrue(all('client_secret' not in data for _, data in self.http.forms))

    def test_cancel_does_not_poll_or_store(self):
        self.http.responses.append(FLOW)
        flow = self.auth.begin_device_flow(('moderator:read:followers',))
        cancel = threading.Event(); cancel.set()
        self.assertIsNone(self.auth.poll_device_flow(flow, cancel))
        self.assertEqual(len(self.http.forms), 1)
        self.assertIsNone(self.store.load())

    def test_denial_and_expiry_do_not_store_or_busy_loop(self):
        self.http.responses.extend([FLOW, OAuthHTTPError(400,'access_denied')])
        flow = self.auth.begin_device_flow(('moderator:read:followers',))
        with self.assertRaises(TwitchAuthError) as context:
            self.auth.poll_device_flow(flow, threading.Event())
        self.assertEqual(context.exception.code, 'access_denied')
        self.assertIsNone(self.store.load())
        with self.assertRaises(TwitchAuthError):
            self.auth.poll_device_flow({**FLOW, 'started_at': -10000.}, threading.Event())

    def test_invalid_user_client_or_scopes_must_not_be_stored(self):
        for bad in ({**VALID, 'client_id':'someone-else'}, {**VALID,'user_id':None},
                    {**VALID, 'scopes': []}):
            with self.subTest(bad=bad):
                self.http.responses.extend([FLOW, PAIR]); self.http.validations.append(bad)
                flow = self.auth.begin_device_flow(('moderator:read:followers',))
                with self.assertRaises(TwitchAuthError):
                    self.auth.poll_device_flow(flow, threading.Event())
                self.assertIsNone(self.store.load())

    def test_restart_validates_and_rotates_expired_tokens_without_secret(self):
        self.store.save(dict(access_token='OLD_ACCESS', refresh_token='OLD_REFRESH',
            expires_at=900., scopes=['moderator:read:followers'], client_id='public-id',
            broadcaster_id='42', login='owner'))
        self.http.validations.extend([OAuthHTTPError(401,'invalid_token'), VALID])
        self.http.responses.append({**PAIR, 'refresh_token':'ROTATED_REFRESH', 'access_token':'ROTATED_ACCESS'})
        token = self.auth.validate_or_refresh()
        self.assertEqual(token['access_token'], 'ROTATED_ACCESS')
        self.assertEqual(self.store.load()['refresh_token'], 'ROTATED_REFRESH')
        self.assertEqual(self.http.forms[0][1]['refresh_token'], 'OLD_REFRESH')
        self.assertNotIn('client_secret', self.http.forms[0][1])
        self.assertEqual(self.http.headers[-1]['Authorization'], 'OAuth ROTATED_ACCESS')

    def test_revoked_nonexpired_token_clears_session_without_refresh_loop(self):
        self.store.save(dict(access_token='OLD_ACCESS', refresh_token='OLD_REFRESH',
            expires_at=9000., scopes=['moderator:read:followers'], client_id='public-id',
            broadcaster_id='42', login='owner'))
        self.http.validations.append(OAuthHTTPError(401,'invalid_token'))
        self.assertIsNone(self.auth.validate_or_refresh())
        self.assertIsNone(self.store.load())
        self.assertEqual(self.http.forms, [])

    def test_failed_refresh_save_does_not_report_connected(self):
        self.store.save(dict(access_token='OLD_ACCESS', refresh_token='OLD_REFRESH',
            expires_at=900., scopes=['moderator:read:followers'], client_id='public-id',
            broadcaster_id='42', login='owner'))
        self.http.validations.append(OAuthHTTPError(401,'invalid_token'))
        self.http.responses.append({**PAIR, 'refresh_token':'ROTATED_REFRESH'})
        self.store.fail_save = True
        with self.assertRaises(TwitchAuthError): self.auth.validate_or_refresh()
        self.assertEqual(self.store.value['refresh_token'], 'OLD_REFRESH')

    def test_invalid_refresh_requires_new_login_not_retry_loop(self):
        self.store.save(dict(access_token='OLD_ACCESS', refresh_token='OLD_REFRESH',
            expires_at=900., scopes=['moderator:read:followers'], client_id='public-id',
            broadcaster_id='42', login='owner'))
        self.http.validations.append(OAuthHTTPError(401,'invalid_token'))
        self.http.responses.append(OAuthHTTPError(400,'invalid_grant'))
        self.assertIsNone(self.auth.validate_or_refresh())
        self.assertIsNone(self.store.load())
        self.assertEqual(len(self.http.forms), 1)

    def test_missing_client_id_and_disconnect(self):
        self.auth = TwitchAuth('', self.http, self.store)
        with self.assertRaises(TwitchAuthError): self.auth.begin_device_flow(('bits:read',))
        self.assertIsNone(self.auth.validate_or_refresh())
        self.store.save(dict(access_token='A', refresh_token='R', expires_at=2000,
            scopes=[], client_id='public-id', broadcaster_id='42', login='owner'))
        self.auth.disconnect()
        self.assertIsNone(self.store.load())

    def test_public_client_config_is_nonsecret(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'public.json'
            path.write_text(json.dumps({'client_id':''}), encoding='utf-8')
            self.assertEqual(load_public_client_id(path), '')
            path.write_text(json.dumps({'client_id':'public-id', 'client_secret':'NEVER'}))
            with self.assertRaises(TwitchAuthError): load_public_client_id(path)

    def test_http_error_does_not_expose_server_body(self):
        err = OAuthHTTPError(400, 'refresh_token=PRIVATE_VALUE')
        self.assertNotIn('PRIVATE_VALUE', str(err))
        self.assertNotIn('PRIVATE_VALUE', repr(err))


if __name__ == '__main__': unittest.main()
