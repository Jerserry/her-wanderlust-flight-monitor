import json
import unittest
from pathlib import Path

import monitor


class ActiveStandbyRouteTests(unittest.TestCase):
    def test_explicit_active_and_standby_states(self):
        self.assertTrue(monitor.route_is_active({"monitoring_status": "active"}))
        self.assertFalse(monitor.route_is_active({"monitoring_status": "standby"}))

    def test_legacy_routes_default_to_active(self):
        self.assertTrue(monitor.route_is_active({"destination": "NRT"}))

    def test_route_configuration_has_22_active_and_22_standby(self):
        root = Path(monitor.ROOT)
        config = json.loads((root / "config" / "routes.json").read_text(encoding="utf-8"))
        routes = config["routes"]
        active = [r for r in routes if monitor.route_is_active(r)]
        standby = [r for r in routes if not monitor.route_is_active(r)]
        self.assertEqual(len(routes), 44)
        self.assertEqual(len(active), 22)
        self.assertEqual(len(standby), 22)
        self.assertFalse({r["destination"] for r in active} & {r["destination"] for r in standby})


if __name__ == "__main__":
    unittest.main()
