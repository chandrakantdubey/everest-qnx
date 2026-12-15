# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Scenario verification tests for S1-A, S1-B, S2-A, S2-B, and QNX-3."""

from __future__ import annotations

import unittest
from fractions import Fraction
from pathlib import Path

from tools.refsim.models import MS_PER_MINUTE, load_scenario, wh_to_wms
from tools.refsim.policies import run_policy
from tools.refsim.sim import (
    check_slack,
    run_all_policies,
    run_sensitivity_plus_3pct,
    verify_invariants,
)

SCENARIOS_DIR = Path(__file__).resolve().parent.parent / "scenarios"


class SixVanScenarioTests(unittest.TestCase):
    def test_s1a_ready_counts_and_checks(self) -> None:
        scen = load_scenario(SCENARIOS_DIR / "s1a.json")
        results = run_all_policies(scen)
        self.assertEqual(results["fcfs"].ready_count, 4)
        self.assertEqual(results["edf"].ready_count, 6)
        self.assertEqual(results["even_split"].ready_count, 4)
        self.assertEqual(results["depot_ready"].ready_count, 6)
        self.assertEqual(results["oracle"].ready_count, 6)

        # E1 and E2 have 60-minute windows for 11 kWh at 11 kW -> 0 min slack, +3% impossible.
        slack = check_slack(results["depot_ready"], min_slack_ms=5 * MS_PER_MINUTE)
        self.assertFalse(slack.passed)
        self.assertEqual(set(slack.violating_vans), {"E1", "E2"})
        sens = run_sensitivity_plus_3pct(scen, "depot_ready")
        self.assertFalse(sens.ready_count_held)
        self.assertEqual(sens.surged.ready_count, 4)

    def test_s1b_ready_counts_and_shortfall(self) -> None:
        scen = load_scenario(SCENARIOS_DIR / "s1b.json")
        results = run_all_policies(scen)
        self.assertEqual(results["fcfs"].ready_count, 4)
        self.assertEqual(results["edf"].ready_count, 5)
        self.assertEqual(results["even_split"].ready_count, 4)
        self.assertEqual(results["depot_ready"].ready_count, 5)
        self.assertEqual(results["oracle"].ready_count, 5)

        e2 = results["depot_ready"].outcome_for("E2")
        self.assertFalse(e2.ready)
        self.assertEqual(e2.shortfall_wms, Fraction(wh_to_wms(11_000)))

    def test_s2a_headline_passes_all_policies_and_robustness_checks(self) -> None:
        scen = load_scenario(SCENARIOS_DIR / "s2a.json")
        results = run_all_policies(scen)
        self.assertEqual(results["fcfs"].ready_count, 4)
        self.assertEqual(results["edf"].ready_count, 5)
        self.assertFalse(results["edf"].outcome_for("V4").ready)
        self.assertEqual(results["even_split"].ready_count, 4)
        self.assertEqual(results["depot_ready"].ready_count, 6)
        self.assertEqual(results["oracle"].ready_count, 6)

        # Every van in DepotReady S2-A has at least 5 minutes of slack and survives +3% energy.
        slack = check_slack(results["depot_ready"], min_slack_ms=5 * MS_PER_MINUTE)
        self.assertTrue(slack.passed)
        sens = run_sensitivity_plus_3pct(scen, "depot_ready")
        self.assertTrue(sens.ready_count_held)
        self.assertEqual(sens.surged.ready_count, 6)

    def test_s2b_ready_counts_shortfall_and_margin_checks(self) -> None:
        scen = load_scenario(SCENARIOS_DIR / "s2b.json")
        results = run_all_policies(scen)
        self.assertEqual(results["fcfs"].ready_count, 4)
        self.assertEqual(results["edf"].ready_count, 4)
        self.assertEqual(results["even_split"].ready_count, 4)
        self.assertEqual(results["depot_ready"].ready_count, 5)
        self.assertEqual(results["oracle"].ready_count, 5)

        # Leftover energy reduces E2 shortfall below the 10.4 kWh upper bound.
        e2 = results["depot_ready"].outcome_for("E2")
        self.assertFalse(e2.ready)
        self.assertLessEqual(e2.shortfall_wms, Fraction(wh_to_wms(10_400)))
        self.assertEqual(e2.shortfall_wms, Fraction(wh_to_wms(11_000) - wh_to_wms(1_916) - wh_to_wms(2) // 3))

        # S2-B has < 1 min spare energy in 05:30-06:30, so slack>=5m and +3% drop to 4/6.
        slack = check_slack(results["depot_ready"], min_slack_ms=5 * MS_PER_MINUTE)
        self.assertFalse(slack.passed)
        sens = run_sensitivity_plus_3pct(scen, "depot_ready")
        self.assertFalse(sens.ready_count_held)
        self.assertEqual(sens.surged.ready_count, 4)

    def test_everest_500w_sliced_even_split_matches_ready_counts(self) -> None:
        for fname in ("s1a.json", "s1b.json", "s2a.json", "s2b.json"):
            scen = load_scenario(SCENARIOS_DIR / fname)
            res = run_policy(scen, "even_split_500w")
            verify_invariants(scen, res)
            self.assertEqual(res.ready_count, 4, msg=fname)


class QnxThreeChargerTests(unittest.TestCase):
    def test_even_split_misses_one_and_depot_ready_finishes_all(self) -> None:
        scen = load_scenario(SCENARIOS_DIR / "qnx3.json")
        results = run_all_policies(scen)
        for name in ("even_split", "depot_ready", "fcfs", "edf", "oracle"):
            verify_invariants(scen, results[name])

        # 2000 W for the 3-minute dip is 100 Wh, plus 50 Wh in the 30 s after the
        # site limit returns: 150 Wh delivered, 50 Wh short of 200 Wh.
        e1 = results["even_split"].outcome_for("E1")
        self.assertFalse(e1.ready)
        self.assertEqual(e1.shortfall_wms, Fraction(wh_to_wms(50)))
        self.assertEqual(results["even_split"].ready_count, 2)
        self.assertTrue(results["even_split"].outcome_for("V1").ready)
        self.assertTrue(results["even_split"].outcome_for("V2").ready)

        self.assertEqual(results["depot_ready"].ready_count, 3)
        self.assertEqual(results["oracle"].ready_count, 3)
        self.assertEqual(results["edf"].ready_count, 3)
        self.assertEqual(results["fcfs"].ready_count, 2)
        self.assertEqual(
            results["fcfs"].outcome_for("E1").shortfall_wms, Fraction(wh_to_wms(150))
        )


if __name__ == "__main__":
    unittest.main()
