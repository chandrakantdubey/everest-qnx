# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Unit tests for all five scheduling policies."""

from __future__ import annotations

import unittest
from fractions import Fraction

from tools.refsim.models import LimitSegment, MS_PER_HOUR, Scenario, VanSpec, wh_to_wms
from tools.refsim.policies import even_split_powers, even_split_sliced_powers, run_policy
from tools.refsim.sim import verify_invariants


class PolicyUnitTests(unittest.TestCase):
    def test_even_split_water_filling_respects_caps(self) -> None:
        vans = [
            VanSpec("V1", 0, MS_PER_HOUR, 11_000, 11_000),
            VanSpec("V2", 0, MS_PER_HOUR, 11_000, 11_000),
            VanSpec("V4", 0, MS_PER_HOUR, 11_000, 7_400),
        ]
        powers = even_split_powers(vans, 25_000)
        self.assertEqual(powers["V4"], Fraction(7_400))
        self.assertEqual(powers["V1"], Fraction(8_800))
        self.assertEqual(powers["V2"], Fraction(8_800))

        sliced = even_split_sliced_powers(vans, 25_000, slice_w=500, max_rounds=100)
        self.assertEqual(sliced["V4"], Fraction(7_400))
        self.assertEqual(sum(sliced.values()), Fraction(25_000))

    def test_fcfs_vs_edf_ordering(self) -> None:
        scen = Scenario(
            name="fcfs_vs_edf",
            description="Late urgent van vs early slack van still charging at arrival.",
            vans=(
                VanSpec("EarlyLong", 0, 3 * MS_PER_HOUR, 22_000, 11_000),
                VanSpec("LateUrgent", MS_PER_HOUR, 2 * MS_PER_HOUR, 11_000, 11_000),
            ),
            site_limits=(LimitSegment(0, 3 * MS_PER_HOUR, 11_000),),
        )
        fcfs = run_policy(scen, "fcfs")
        edf = run_policy(scen, "edf")
        verify_invariants(scen, fcfs)
        verify_invariants(scen, edf)

        self.assertEqual(fcfs.ready_count, 1)
        self.assertTrue(fcfs.outcome_for("EarlyLong").ready)
        self.assertFalse(fcfs.outcome_for("LateUrgent").ready)

        self.assertEqual(edf.ready_count, 2)

    def test_online_depot_ready_vs_offline_oracle_divergence(self) -> None:
        # Unknown arrival C at t=1h enables B+C (2/3) for oracle while online commits
        # early capacity to larger van A and ends with 1/3.
        scen = Scenario(
            name="online_vs_oracle",
            description="Online commits to A before C arrives; oracle chooses B+C.",
            vans=(
                VanSpec("A", 0, 2 * MS_PER_HOUR, 22_000, 11_000),
                VanSpec("B", 0, 2 * MS_PER_HOUR, 11_000, 11_000),
                VanSpec("C", MS_PER_HOUR, 2 * MS_PER_HOUR, 11_000, 11_000),
            ),
            site_limits=(LimitSegment(0, 2 * MS_PER_HOUR, 11_000),),
        )
        online = run_policy(scen, "depot_ready")
        oracle = run_policy(scen, "oracle")
        verify_invariants(scen, online)
        verify_invariants(scen, oracle)

        self.assertEqual(online.ready_count, 1)
        self.assertEqual(oracle.ready_count, 2)
        self.assertTrue(oracle.outcome_for("B").ready)
        self.assertTrue(oracle.outcome_for("C").ready)
        self.assertEqual(online.outcome_for("A").delivered_wms, Fraction(wh_to_wms(22_000)))


if __name__ == "__main__":
    unittest.main()
