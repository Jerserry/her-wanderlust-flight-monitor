import json
import tempfile
import unittest
from pathlib import Path

from monitor_state import MonitorStateError, load_monitor_state, persist_quota_pause, validate_monitor_state


VALID_STATE = {
    "schema_version": 1,
    "provider": "serpapi",
    "api": {
        "status": "PAUSED_QUOTA",
        "pause_reason": "monthly_quota_exhausted",
        "paused_at": "2026-12-02T15:20:16+08:00",
        "quota_period": "unknown",
        "reported_limit": 250,
        "reported_usage": 252,
        "recovery_requires_manual_confirmation": True,
    },
    "checkpoint": {
        "cycle_id": "2026-12",
        "completed_pairs": ["NRT|round_trip|2027-03-10|2027-03-17"],
        "failed_pairs": [],
        "last_completed_at": "2026-12-03T13:00:00+08:00",
    },
    "updated_at": "2026-12-03T14:00:00+08:00",
}


class MonitorStateValidationTests(unittest.TestCase):
    def test_accepts_valid_state(self):
        self.assertEqual(validate_monitor_state(VALID_STATE), VALID_STATE)

    def test_rejects_unknown_status(self):
        state = json.loads(json.dumps(VALID_STATE))
        state["api"]["status"] = "RUNNING"
        with self.assertRaisesRegex(MonitorStateError, "status"):
            validate_monitor_state(state)

    def test_rejects_unsupported_schema(self):
        state = json.loads(json.dumps(VALID_STATE))
        state["schema_version"] = 2
        with self.assertRaisesRegex(MonitorStateError, "schema_version"):
            validate_monitor_state(state)

    def test_rejects_invalid_or_reversed_date_pair(self):
        for key in (
            "NRT|round_trip|2027-02-30|2027-03-07",
            "NRT|round_trip|2027-03-17|2027-03-10",
            "NRT|one_way|2027-03-10|2027-03-17",
        ):
            with self.subTest(key=key):
                state = json.loads(json.dumps(VALID_STATE))
                state["checkpoint"]["completed_pairs"] = [key]
                with self.assertRaises(MonitorStateError):
                    validate_monitor_state(state)

    def test_rejects_duplicate_completed_pairs(self):
        state = json.loads(json.dumps(VALID_STATE))
        state["checkpoint"]["completed_pairs"].append(
            state["checkpoint"]["completed_pairs"][0]
        )
        with self.assertRaisesRegex(MonitorStateError, "duplicates"):
            validate_monitor_state(state)

    def test_rejects_timezone_naive_timestamp(self):
        state = json.loads(json.dumps(VALID_STATE))
        state["updated_at"] = "2026-12-03T14:00:00"
        with self.assertRaisesRegex(MonitorStateError, "timezone"):
            validate_monitor_state(state)

    def test_missing_file_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(MonitorStateError, "missing"):
                load_monitor_state(Path(directory) / "missing.json")

    def test_corrupt_json_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaisesRegex(MonitorStateError, "invalid JSON"):
                load_monitor_state(path)

    def test_loads_valid_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            path.write_text(json.dumps(VALID_STATE), encoding="utf-8")
            self.assertEqual(load_monitor_state(path), VALID_STATE)


    def test_persists_quota_pause_atomically_and_requires_manual_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            state = json.loads(json.dumps(VALID_STATE))
            state["api"]["status"] = "ACTIVE"
            state["api"]["pause_reason"] = None
            state["api"]["paused_at"] = None
            path.write_text(json.dumps(state), encoding="utf-8")
            saved = persist_quota_pause(path, "2026-12-03T18:00:00+08:00")
            self.assertEqual(saved["api"]["status"], "PAUSED_QUOTA")
            self.assertEqual(saved["api"]["pause_reason"], "http_429_rate_limit")
            self.assertTrue(saved["api"]["recovery_requires_manual_confirmation"])
            self.assertEqual(saved["updated_at"], "2026-12-03T18:00:00+08:00")

    def test_atomic_replace_failure_keeps_original_state_and_fails_closed(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            original = json.loads(json.dumps(VALID_STATE))
            original["api"]["status"] = "ACTIVE"
            original["api"]["pause_reason"] = None
            original["api"]["paused_at"] = None
            path.write_text(json.dumps(original), encoding="utf-8")
            with patch("monitor_state.os.replace", side_effect=OSError("disk error")):
                with self.assertRaisesRegex(MonitorStateError, "Unable to persist"):
                    persist_quota_pause(path, "2026-12-03T18:00:00+08:00")
            self.assertEqual(load_monitor_state(path)["api"]["status"], "ACTIVE")

    def test_quota_pause_write_fails_closed_when_state_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.json"
            with self.assertRaisesRegex(MonitorStateError, "missing"):
                persist_quota_pause(path, "2026-12-03T18:00:00+08:00")


if __name__ == "__main__":
    unittest.main()
