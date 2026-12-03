import json
import re
import unittest
from pathlib import Path

import monitor


class ScheduleSearchMetricsTests(unittest.TestCase):
    def test_current_configuration_estimates_22_active_routes_twice_weekly(self):
        root = Path(monitor.ROOT)
        routes_config = json.loads(
            (root / "config" / "routes.json").read_text(encoding="utf-8")
        )
        flexible_config = json.loads(
            (root / "config" / "flexible_dates.json").read_text(encoding="utf-8")
        )
        active_routes = [
            route for route in routes_config["routes"]
            if monitor.route_is_active(route)
        ]

        metrics = monitor.calculate_search_metrics(
            len(active_routes),
            flexible_config["search_pairs_per_destination_per_run"],
        )

        self.assertEqual(len(active_routes), 22)
        self.assertEqual(metrics["runs_per_week"], 2)
        self.assertEqual(metrics["searches_per_run"], 22)
        self.assertEqual(metrics["searches_per_week"], 44)
        self.assertEqual(metrics["searches_per_month_estimate"], 191)
        self.assertEqual(metrics["searches_per_day"], 6.29)

    def test_standby_routes_are_not_included_in_active_count(self):
        root = Path(monitor.ROOT)
        routes_config = json.loads(
            (root / "config" / "routes.json").read_text(encoding="utf-8")
        )
        active_count = sum(
            monitor.route_is_active(route) for route in routes_config["routes"]
        )
        metrics = monitor.calculate_search_metrics(active_count, 1)

        self.assertEqual(active_count, 22)
        self.assertEqual(metrics["searches_per_run"], 22)

    def test_metrics_recalculate_when_route_or_pair_count_changes(self):
        metrics = monitor.calculate_search_metrics(
            active_route_count=20,
            pairs_per_route=2,
            runs_per_week=2,
        )

        self.assertEqual(metrics["searches_per_run"], 40)
        self.assertEqual(metrics["searches_per_week"], 80)
        self.assertEqual(metrics["searches_per_month_estimate"], 348)
        self.assertEqual(metrics["searches_per_day"], 11.43)

    def test_workflow_cron_matches_published_schedule_metadata(self):
        root = Path(monitor.ROOT)
        workflow = (
            root / ".github" / "workflows" / "flight-monitor.yml"
        ).read_text(encoding="utf-8")
        cron_values = re.findall("cron:\\s*['\\\"]([^'\\\"]+)['\\\"]", workflow)

        self.assertEqual(cron_values, [monitor.MONITOR_SCHEDULE["cron_utc"]])
        self.assertEqual(
            monitor.MONITOR_SCHEDULE["days"], ["Tuesday", "Friday"]
        )
        self.assertEqual(monitor.MONITOR_SCHEDULE["time"], "18:00")
        self.assertEqual(
            monitor.MONITOR_SCHEDULE["timezone"], "Asia/Kuala_Lumpur"
        )


if __name__ == "__main__":
    unittest.main()
