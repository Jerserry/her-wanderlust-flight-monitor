import json
import unittest
from unittest.mock import patch

from scripts.check_previous_run import GuardError, evaluate_runs, fetch_workflow_runs


def run(run_id, number, status, conclusion, attempt=1):
    return {
        "id": run_id,
        "run_number": number,
        "run_attempt": attempt,
        "status": status,
        "conclusion": conclusion,
    }


class PreviousWorkflowGuardTests(unittest.TestCase):
    def setUp(self):
        self.runs = [
            run(900, 9, "completed", "success"),
            run(1000, 10, "in_progress", None),
        ]

    def test_previous_success_allows_first_attempt(self):
        self.assertTrue(evaluate_runs(self.runs, 1000, 10, 1))

    def test_previous_failure_blocks_even_if_state_file_might_still_be_active(self):
        runs = [
            run(900, 9, "completed", "failure"),
            run(1000, 10, "in_progress", None),
        ]
        with self.assertRaisesRegex(GuardError, "not a confirmed success"):
            evaluate_runs(runs, 1000, 10, 1)

    def test_previous_cancelled_run_blocks(self):
        runs = [
            run(900, 9, "completed", "cancelled"),
            run(1000, 10, "in_progress", None),
        ]
        with self.assertRaises(GuardError):
            evaluate_runs(runs, 1000, 10, 1)

    def test_previous_incomplete_run_blocks(self):
        runs = [
            run(900, 9, "in_progress", None),
            run(1000, 10, "in_progress", None),
        ]
        with self.assertRaises(GuardError):
            evaluate_runs(runs, 1000, 10, 1)

    def test_rerun_attempt_is_always_blocked(self):
        with self.assertRaisesRegex(GuardError, "reruns are blocked"):
            evaluate_runs(self.runs, 1000, 10, 2)

    def test_manual_dispatch_requires_explicit_recovery_approval(self):
        failed_runs = [
            run(900, 9, "completed", "failure"),
            run(1000, 10, "in_progress", None),
        ]
        with self.assertRaises(GuardError):
            evaluate_runs(
                failed_runs, 1000, 10, 1,
                event_name="workflow_dispatch", recovery_approved=False,
            )

    def test_explicit_manual_recovery_can_override_completed_failure(self):
        failed_runs = [
            run(900, 9, "completed", "failure"),
            run(1000, 10, "in_progress", None),
        ]
        self.assertTrue(evaluate_runs(
            failed_runs, 1000, 10, 1,
            event_name="workflow_dispatch", recovery_approved=True,
        ))

    def test_manual_recovery_success_is_already_allowed_without_bypass(self):
        successful_runs = [run(900, 9, "completed", "success"), run(1000, 10, "in_progress", None)]
        self.assertTrue(evaluate_runs(successful_runs, 1000, 10, 1,
            event_name="workflow_dispatch", recovery_approved=True))

    def test_manual_recovery_only_allows_explicit_failure_conclusions(self):
        for conclusion in ("failure", "cancelled", "timed_out", "action_required"):
            with self.subTest(conclusion=conclusion):
                runs = [run(900, 9, "completed", conclusion), run(1000, 10, "in_progress", None)]
                self.assertTrue(evaluate_runs(runs, 1000, 10, 1,
                    event_name="workflow_dispatch", recovery_approved=True))

    def test_manual_recovery_rejects_unknown_and_non_failure_conclusions(self):
        for conclusion in ("neutral", "skipped", "stale", "startup_failure", ""):
            with self.subTest(conclusion=conclusion):
                runs = [run(900, 9, "completed", conclusion), run(1000, 10, "in_progress", None)]
                with self.assertRaises(GuardError):
                    evaluate_runs(runs, 1000, 10, 1,
                        event_name="workflow_dispatch", recovery_approved=True)

    def test_manual_recovery_rejects_missing_conclusion(self):
        runs = [run(900, 9, "completed", None), run(1000, 10, "in_progress", None)]
        with self.assertRaises(GuardError):
            evaluate_runs(runs, 1000, 10, 1,
                event_name="workflow_dispatch", recovery_approved=True)

    def test_manual_recovery_cannot_override_incomplete_run(self):
        incomplete_runs = [
            run(900, 9, "in_progress", None),
            run(1000, 10, "in_progress", None),
        ]
        with self.assertRaises(GuardError):
            evaluate_runs(
                incomplete_runs, 1000, 10, 1,
                event_name="workflow_dispatch", recovery_approved=True,
            )

    def test_missing_current_run_blocks(self):
        with self.assertRaisesRegex(GuardError, "Current run is missing"):
            evaluate_runs([run(900, 9, "completed", "success")], 1000, 10, 1)

    def test_no_previous_run_blocks(self):
        with self.assertRaisesRegex(GuardError, "No previous workflow run"):
            evaluate_runs([run(1000, 10, "in_progress", None)], 1000, 10, 1)

    def test_invalid_history_blocks(self):
        with self.assertRaisesRegex(GuardError, "response is invalid"):
            evaluate_runs(None, 1000, 10, 1)

    def test_github_api_failure_blocks(self):
        def failed_opener(*args, **kwargs):
            raise OSError("offline")
        with self.assertRaisesRegex(GuardError, "Unable to verify"):
            fetch_workflow_runs("owner/repo", "flight-monitor.yml", "token", opener=failed_opener)

    def test_missing_credentials_blocks(self):
        with self.assertRaisesRegex(GuardError, "unavailable"):
            fetch_workflow_runs("owner/repo", "flight-monitor.yml", "")

    def test_malformed_non_object_run_blocks(self):
        with self.assertRaisesRegex(GuardError, "malformed run"):
            evaluate_runs([run(900, 9, "completed", "success"), "not-an-object"], 1000, 10, 1)

    def test_run_with_missing_required_fields_blocks(self):
        malformed = [{"id": 900, "run_number": 9, "status": "completed"}]
        with self.assertRaisesRegex(GuardError, "invalid run conclusion"):
            evaluate_runs(malformed + [run(1000, 10, "in_progress", None)], 1000, 10, 1)

    def test_wrong_run_id_type_blocks(self):
        malformed = [{"id": True, "run_number": 9, "status": "completed", "conclusion": "success"}]
        with self.assertRaisesRegex(GuardError, "run id is invalid"):
            evaluate_runs(malformed + [run(1000, 10, "in_progress", None)], 1000, 10, 1)

    def test_wrong_run_number_type_blocks(self):
        malformed = [{"id": 900, "run_number": 9.5, "status": "completed", "conclusion": "success"}]
        with self.assertRaisesRegex(GuardError, "run number is invalid"):
            evaluate_runs(malformed + [run(1000, 10, "in_progress", None)], 1000, 10, 1)

    def test_invalid_current_run_number_blocks(self):
        with self.assertRaisesRegex(GuardError, "Current GitHub run number is invalid"):
            evaluate_runs(self.runs, "1000", "10.5", "1")

    def test_manual_approval_does_not_override_incomplete_with_missing_conclusion(self):
        malformed = [
            run(900, 9, "completed", None),
            run(1000, 10, "in_progress", None),
        ]
        with self.assertRaisesRegex(GuardError, "cannot override an incomplete"):
            evaluate_runs(malformed, 1000, 10, 1, event_name="workflow_dispatch", recovery_approved=True)

    def test_approval_on_non_dispatch_event_does_not_override_failure(self):
        failed = [
            run(900, 9, "completed", "failure"),
            run(1000, 10, "in_progress", None),
        ]
        with self.assertRaisesRegex(GuardError, "not a confirmed success"):
            evaluate_runs(failed, 1000, 10, 1, event_name="schedule", recovery_approved=True)

    def test_api_payload_without_workflow_runs_blocks(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return b'{"unexpected": []}'
        with self.assertRaisesRegex(GuardError, "payload is invalid"):
            fetch_workflow_runs("owner/repo", "flight-monitor.yml", "token", opener=lambda *a, **k: Response())

    def test_unexpected_api_adapter_error_blocks(self):
        def broken_opener(*args, **kwargs):
            raise RuntimeError("unexpected adapter failure")
        with self.assertRaisesRegex(GuardError, "Unable to verify"):
            fetch_workflow_runs("owner/repo", "flight-monitor.yml", "token", opener=broken_opener)


if __name__ == "__main__":
    unittest.main()
