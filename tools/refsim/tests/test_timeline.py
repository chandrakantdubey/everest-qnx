# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Unit tests for tools.refsim --timeline JSON export."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from fractions import Fraction
from pathlib import Path

from tools.refsim.cli import main as cli_main

SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "scenarios"


class TimelineExportTests(unittest.TestCase):
    def test_timeline_flag_exports_exact_strings_and_conserves_energy(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(
                [
                    "--scenario",
                    str(SCENARIOS_DIR / "s2a.json"),
                    "--policy",
                    "fcfs",
                    "--policy",
                    "edf",
                    "--policy",
                    "even_split",
                    "--policy",
                    "depot_ready",
                    "--timeline",
                ]
            )
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(len(data), 1)
        scen_obj = data[0]
        self.assertEqual(scen_obj["scenario"], "S2-A")
        self.assertEqual(len(scen_obj["vans"]), 6)
        self.assertEqual(len(scen_obj["site_limits"]), 3)

        for policy_name in ("fcfs", "edf", "even_split", "depot_ready"):
            p = scen_obj["policies"][policy_name]
            timeline = p["timeline"]
            self.assertGreater(len(timeline), 0)

            for iv in timeline:
                self.assertIsInstance(iv["start"], str)
                self.assertIsInstance(iv["end"], str)
                self.assertIsInstance(iv["start_ms"], str)
                self.assertIsInstance(iv["end_ms"], str)
                self.assertIsInstance(iv["site_limit_w"], str)
                self.assertIsInstance(iv["total_power_w"], str)
                site_limit = Fraction(iv["site_limit_w"])
                total_w = Fraction(iv["total_power_w"])
                self.assertLessEqual(total_w, site_limit)

                sum_van_w = Fraction(0)
                for vid, p_str in iv["powers_w"].items():
                    self.assertIsInstance(p_str, str)
                    self.assertIsInstance(iv["delivered_wh"][vid], str)
                    sum_van_w += Fraction(p_str)
                self.assertEqual(sum_van_w, total_w)

            # Final interval cumulative delivered_wh must match outcome delivered_wh exactly.
            final_delivered = timeline[-1]["delivered_wh"]
            for outcome in p["outcomes"]:
                self.assertEqual(final_delivered[outcome["van_id"]], outcome["delivered_wh"])

        self.assertEqual(scen_obj["policies"]["depot_ready"]["ready_count"], 6)
        self.assertEqual(scen_obj["policies"]["edf"]["ready_count"], 5)
        self.assertEqual(scen_obj["policies"]["even_split"]["ready_count"], 4)
        self.assertEqual(scen_obj["policies"]["fcfs"]["ready_count"], 4)


if __name__ == "__main__":
    unittest.main()
