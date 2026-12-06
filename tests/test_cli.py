"""Small CLI helpers that do not need a printer."""

from __future__ import annotations

import unittest

from mizink.cli import _battery_pct


class BatteryTests(unittest.TestCase):
    def test_prefers_battery_pct(self):
        # Firmware 1.1.4_0106 returns battery=3 (a status code) and battery_pct=87.
        self.assertEqual(_battery_pct({"battery": 3, "battery_pct": 87}), 87)

    def test_falls_back_to_battery(self):
        self.assertEqual(_battery_pct({"battery": 55}), 55)


if __name__ == "__main__":
    unittest.main()
