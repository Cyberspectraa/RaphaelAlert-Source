"""Real Twitch subscription responses may include response-only transport fields."""
from __future__ import annotations
import unittest
from test_twitch_eventsub import EventSubTests, FakeHTTP


class ResponseExtraTransportHTTP(FakeHTTP):
    def post_json(self, url, body, headers, timeout=10):
        response = super().post_json(url, body, headers, timeout)
        # The API serialises its own independent response: it does not mutate
        # the caller's request object as our simple fake ordinarily would.
        response['data'][0]['transport'] = {
            **response['data'][0]['transport'],
            'connected_at': '2026-09-24T12:00:00Z',
        }
        return response


class TwitchResponseTransportTests(unittest.TestCase):
    def test_response_connected_at_must_not_disable_successfully_created_subscription(self):
        fixture = EventSubTests()
        fixture.setUp()
        fixture.http = ResponseExtraTransportHTTP()
        fixture.client.http = fixture.http
        fixture.welcome()
        self.assertEqual(fixture.client.snapshot()['status'], 'connected')
        self.assertEqual(len(fixture.http.calls), 6)


if __name__ == '__main__':
    unittest.main()
