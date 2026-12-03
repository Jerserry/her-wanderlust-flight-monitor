import unittest
from unittest.mock import patch

import requests

import monitor


class FakeResponse:
    def __init__(self, status_code, payload=None, headers=None, reason="Too Many Requests"):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}
        self.reason = reason

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            error = requests.HTTPError(f"{self.status_code} {self.reason}")
            error.response = self
            raise error


class SerpApiResilienceTests(unittest.TestCase):
    def setUp(self):
        monitor.LAST_REQUEST_STARTED = None

    @patch("monitor.pace_serpapi_request")
    @patch("monitor.time.sleep")
    @patch("monitor.requests.get")
    def test_retries_one_429_then_handles_response_without_network(self, get, sleep, pace):
        get.side_effect = [
            FakeResponse(429, headers={"Retry-After": "0"}),
            FakeResponse(200, {"best_flights": [], "other_flights": []}, reason="OK"),
        ]
        with self.assertRaisesRegex(RuntimeError, "No priced round-trip"):
            monitor.search_fares(
                {"destination": "NRT"}, "test-key", "2026-11-18T12:00:00+08:00",
                "2026-12-01", "2026-12-08"
            )
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(0)

    @patch("monitor.pace_serpapi_request")
    @patch("monitor.time.sleep")
    @patch("monitor.requests.get")
    def test_second_429_stops_after_bounded_retry(self, get, sleep, pace):
        get.side_effect = [
            FakeResponse(429, headers={"Retry-After": "0"}),
            FakeResponse(429, headers={"Retry-After": "0"}),
        ]
        with self.assertRaises(monitor.SerpApiRateLimitError):
            monitor.search_fares(
                {"destination": "NRT"}, "test-key", "2026-11-18T12:00:00+08:00",
                "2026-12-01", "2026-12-08"
            )
        self.assertEqual(get.call_count, 2)
        sleep.assert_called_once_with(0)

    @patch("monitor.load_monitor_state")
    def test_preflight_blocks_active_state_requiring_manual_confirmation(self, load_state):
        load_state.return_value = {"api": {"status": "ACTIVE", "recovery_requires_manual_confirmation": True}}
        with self.assertRaisesRegex(SystemExit, "manual recovery confirmation"):
            monitor.preflight_serpapi()

    @patch("monitor.load_monitor_state")
    def test_preflight_allows_active_state_after_explicit_confirmation(self, load_state):
        state = {"api": {"status": "ACTIVE", "recovery_requires_manual_confirmation": False}}
        load_state.return_value = state
        self.assertIs(monitor.preflight_serpapi(), state)

    @patch("monitor.load_monitor_state")
    def test_preflight_blocks_missing_manual_confirmation_flag(self, load_state):
        load_state.return_value = {"api": {"status": "ACTIVE"}}
        with self.assertRaisesRegex(SystemExit, "manual recovery confirmation"):
            monitor.preflight_serpapi()

    @patch("monitor.load_monitor_state")
    def test_preflight_blocks_non_boolean_manual_confirmation(self, load_state):
        load_state.return_value = {"api": {"status": "ACTIVE", "recovery_requires_manual_confirmation": 0}}
        with self.assertRaisesRegex(SystemExit, "manual recovery confirmation"):
            monitor.preflight_serpapi()

    @patch("monitor.load_monitor_state")
    def test_preflight_blocks_quota_pause_even_when_confirmation_is_false(self, load_state):
        load_state.return_value = {"api": {"status": "PAUSED_QUOTA", "recovery_requires_manual_confirmation": False}}
        with self.assertRaisesRegex(SystemExit, "PAUSED_QUOTA"):
            monitor.preflight_serpapi()

    def test_schedule_estimates_use_two_runs_per_week(self):
        self.assertEqual(monitor.RUNS_PER_WEEK, 2)
        self.assertEqual(monitor.search_schedule_estimates(44, 2), {
            "searches_per_run": 88,
            "searches_per_week": 176,
            "searches_per_month_estimate": 765,
            "searches_per_day": 25.14,
        })

    def test_safe_error_hides_request_url_and_credentials(self):
        error = requests.HTTPError(
            "429 Client Error for url: https://serpapi.com/search.json?api_key=secret-token"
        )
        with patch.dict("os.environ", {"SERPAPI_API_KEY": "secret-token"}):
            message = monitor.safe_error(error)
        self.assertNotIn("serpapi.com", message)
        self.assertNotIn("secret-token", message)
        self.assertIn("[request URL hidden]", message)


if __name__ == "__main__":
    unittest.main()
