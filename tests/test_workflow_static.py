"""Static safety assertions for the production flight-monitor workflow."""
import inspect
import re
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/flight-monitor.yml"
VALIDATION = Path(__file__).resolve().parents[1] / ".github/workflows/validate-flexible-monitor.yml"


class FlightMonitorWorkflowStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")
        cls.validation = VALIDATION.read_text(encoding="utf-8")

    def test_schedule_cron_matches_monitor_metadata(self):
        cron = re.search(r'(?m)^    - cron: "([^"]+)"        self.assertLess(
            self.workflow.index("name: Verify previous workflow run safety"),
            self.workflow.index("run: python monitor.py"),
        )

    def test_workflow_has_minimum_required_permissions(self):
        self.assertRegex(self.workflow, r"(?m)^permissions:\n  actions: read\n  contents: write\s")

    def test_guard_receives_github_token(self):
        guard_start = self.workflow.index("name: Verify previous workflow run safety")
        guard_end = self.workflow.index("      - uses: actions/setup-python", guard_start)
        guard_step = self.workflow[guard_start:guard_end]
        self.assertIn("GH_TOKEN: " + "$" + "{{ github.token }}", guard_step)
        self.assertIn("run: python scripts/check_previous_run.py", guard_step)

    def test_guard_step_does_not_receive_serpapi_secret(self):
        guard_start = self.workflow.index("name: Verify previous workflow run safety")
        guard_end = self.workflow.index("      - uses: actions/setup-python", guard_start)
        self.assertNotIn("SERPAPI_API_KEY", self.workflow[guard_start:guard_end])

    def test_serpapi_secret_is_scoped_to_monitor_step(self):
        monitor_start = self.workflow.index("name: Check flight prices with SerpApi")
        monitor_end = self.workflow.index("      - name: Save price history", monitor_start)
        self.assertIn("SERPAPI_API_KEY: " + "$" + "{{ secrets.SERPAPI_API_KEY }}", self.workflow[monitor_start:monitor_end])

    def test_final_state_save_runs_always(self):
        save_start = self.workflow.index("name: Save price history and monitor safety state")
        save_step = self.workflow[save_start:]
        self.assertRegex(save_step, r"(?m)^        if: always\(\)")

    def test_validation_push_paths_cover_safety_files(self):
        push = re.search(r"(?ms)^  push:\n(.*?)(?=^  pull_request:)", self.validation)
        self.assertIsNotNone(push)
        for path in ("scripts/check_previous_run.py", "monitor_state.py", ".github/workflows/flight-monitor.yml"):
            self.assertIn(path, push.group(1))

    def test_validation_pull_request_paths_cover_safety_files(self):
        pr = re.search(r"(?ms)^  pull_request:\n(.*?)(?=^  workflow_dispatch:)", self.validation)
        self.assertIsNotNone(pr)
        for path in ("scripts/check_previous_run.py", "monitor_state.py", ".github/workflows/flight-monitor.yml"):
            self.assertIn(path, pr.group(1))


if __name__ == "__main__":
    unittest.main()
, self.workflow)
        self.assertIsNotNone(cron)
        self.assertEqual(cron.group(1), monitor.MONITOR_SCHEDULE["cron_utc"])
        self.assertEqual(monitor.MONITOR_SCHEDULE["days"], ["Tuesday", "Friday"])
        self.assertEqual(monitor.MONITOR_SCHEDULE["time"], "18:00")
        self.assertEqual(monitor.MONITOR_SCHEDULE["timezone"], "Asia/Kuala_Lumpur")
        self.assertEqual(monitor.RUNS_PER_WEEK, 2)

    def test_schedule_estimates_use_centralized_frequency(self):
        self.assertNotIn("* 4", inspect.getsource(monitor.search_schedule_estimates))
        estimates = monitor.search_schedule_estimates(44, 2)
        self.assertEqual(estimates["searches_per_week"], estimates["searches_per_run"] * 2)

    def test_guard_precedes_serpapi_monitor(self):
        self.assertLess(
            self.workflow.index("name: Verify previous workflow run safety"),
            self.workflow.index("run: python monitor.py"),
        )

    def test_workflow_has_minimum_required_permissions(self):
        self.assertRegex(self.workflow, r"(?m)^permissions:\n  actions: read\n  contents: write\s")

    def test_guard_receives_github_token(self):
        guard_start = self.workflow.index("name: Verify previous workflow run safety")
        guard_end = self.workflow.index("      - uses: actions/setup-python", guard_start)
        guard_step = self.workflow[guard_start:guard_end]
        self.assertIn("GH_TOKEN: " + "$" + "{{ github.token }}", guard_step)
        self.assertIn("run: python scripts/check_previous_run.py", guard_step)

    def test_guard_step_does_not_receive_serpapi_secret(self):
        guard_start = self.workflow.index("name: Verify previous workflow run safety")
        guard_end = self.workflow.index("      - uses: actions/setup-python", guard_start)
        self.assertNotIn("SERPAPI_API_KEY", self.workflow[guard_start:guard_end])

    def test_serpapi_secret_is_scoped_to_monitor_step(self):
        monitor_start = self.workflow.index("name: Check flight prices with SerpApi")
        monitor_end = self.workflow.index("      - name: Save price history", monitor_start)
        self.assertIn("SERPAPI_API_KEY: " + "$" + "{{ secrets.SERPAPI_API_KEY }}", self.workflow[monitor_start:monitor_end])

    def test_final_state_save_runs_always(self):
        save_start = self.workflow.index("name: Save price history and monitor safety state")
        save_step = self.workflow[save_start:]
        self.assertRegex(save_step, r"(?m)^        if: always\(\)")

    def test_validation_push_paths_cover_safety_files(self):
        push = re.search(r"(?ms)^  push:\n(.*?)(?=^  pull_request:)", self.validation)
        self.assertIsNotNone(push)
        for path in ("scripts/check_previous_run.py", "monitor_state.py", ".github/workflows/flight-monitor.yml"):
            self.assertIn(path, push.group(1))

    def test_validation_pull_request_paths_cover_safety_files(self):
        pr = re.search(r"(?ms)^  pull_request:\n(.*?)(?=^  workflow_dispatch:)", self.validation)
        self.assertIsNotNone(pr)
        for path in ("scripts/check_previous_run.py", "monitor_state.py", ".github/workflows/flight-monitor.yml"):
            self.assertIn(path, pr.group(1))


if __name__ == "__main__":
    unittest.main()
