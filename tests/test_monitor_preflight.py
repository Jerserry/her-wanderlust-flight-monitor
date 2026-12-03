import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import monitor


VALID_STATE = {
    "schema_version": 1,
    "provider": "serpapi",
    "api": {
        "status": "ACTIVE",
        "pause_reason": None,
        "paused_at": None,
        "quota_period": "unknown",
        "reported_limit": None,
        "reported_usage": None,
        "recovery_requires_manual_confirmation": False,
    },
    "checkpoint": {
        "cycle_id": "2026-12",
        "completed_pairs": [],
        "failed_pairs": [],
        "last_completed_at": None,
    },
    "updated_at": "2026-12-03T14:00:00+08:00",
}


class SerpApiPreflightTests(unittest.TestCase):
    def write_state(self, directory, status="ACTIVE"):
        state = json.loads(json.dumps(VALID_STATE))
        state["api"]["status"] = status
        path = Path(directory) / "monitor_state.json"
        path.write_text(json.dumps(state), encoding="utf-8")
        return path

    def assert_main_blocked_without_search(self, state_path, expected_message):
        with patch.object(monitor, "STATE_PATH", state_path), patch.dict(
            "os.environ", {"SERPAPI_API_KEY": "test-key"}
        ), patch("monitor.requests.get") as get:
            with self.assertRaisesRegex(SystemExit, expected_message):
                monitor.main()
        get.assert_not_called()

    def test_active_state_passes_preflight(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_state(directory, "ACTIVE")
            state = monitor.preflight_serpapi(path)
            self.assertEqual(state["api"]["status"], "ACTIVE")

    def test_paused_quota_blocks_main_before_any_request(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_state(directory, "PAUSED_QUOTA")
            self.assert_main_blocked_without_search(path, "PAUSED_QUOTA")

    def test_paused_error_blocks_main_before_any_request(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_state(directory, "PAUSED_ERROR")
            self.assert_main_blocked_without_search(path, "PAUSED_ERROR")

    def test_validation_required_blocks_main_before_any_request(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_state(directory, "VALIDATION_REQUIRED")
            self.assert_main_blocked_without_search(path, "VALIDATION_REQUIRED")

    def test_recovery_check_is_not_general_search_permission(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_state(directory, "RECOVERY_CHECK")
            self.assert_main_blocked_without_search(path, "RECOVERY_CHECK")

    def test_missing_state_blocks_main_before_any_request(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.json"
            self.assert_main_blocked_without_search(path, "state is missing")

    def test_corrupt_state_blocks_main_before_any_request(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "monitor_state.json"
            path.write_text("{broken", encoding="utf-8")
            self.assert_main_blocked_without_search(path, "invalid JSON")


if __name__ == "__main__":
    unittest.main()
