# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Unit tests for exact integer flow solvers in tools.refsim.flow."""

from __future__ import annotations

import unittest
from fractions import Fraction

from tools.refsim.flow import (
    FlowDemand,
    FlowSlot,
    select_ready_subset,
    solve_min_cost_schedule,
)
from tools.refsim.models import MS_PER_HOUR


class FlowSolverTests(unittest.TestCase):
    def test_feasible_subset_returns_all_and_prefers_earlier_slots(self) -> None:
        slots = [
            FlowSlot(Fraction(0), Fraction(MS_PER_HOUR), 11_000),
            FlowSlot(Fraction(MS_PER_HOUR), Fraction(2 * MS_PER_HOUR), 22_000),
        ]
        demands = [
            FlowDemand("A", 0, 2 * MS_PER_HOUR, Fraction(11_000 * MS_PER_HOUR), 11_000, 0, 0),
        ]
        ready = select_ready_subset(slots, demands)
        self.assertEqual(ready, [0])

        alloc = solve_min_cost_schedule(slots, demands, ready)
        self.assertEqual(alloc[0][0], Fraction(11_000 * MS_PER_HOUR))
        self.assertEqual(alloc[1][0], Fraction(0))

    def test_infeasible_maximizes_cardinality_over_earliest_departure(self) -> None:
        # One 22 kWh early van conflicts with two 11 kWh later vans in a 22 kWh window.
        slots = [FlowSlot(Fraction(0), Fraction(2 * MS_PER_HOUR), 11_000)]
        demands = [
            FlowDemand("BigEarly", 0, 2 * MS_PER_HOUR, Fraction(22_000 * MS_PER_HOUR), 11_000, 0, 0),
            FlowDemand("Small1", 0, 2 * MS_PER_HOUR, Fraction(11_000 * MS_PER_HOUR), 11_000, 1, 1),
            FlowDemand("Small2", 0, 2 * MS_PER_HOUR, Fraction(11_000 * MS_PER_HOUR), 11_000, 2, 2),
        ]
        ready = select_ready_subset(slots, demands)
        self.assertEqual(ready, [1, 2])

    def test_infeasible_tie_breaks_by_earliest_departure_and_gives_leftover(self) -> None:
        slots = [FlowSlot(Fraction(0), Fraction(MS_PER_HOUR), 15_000)]
        demands = [
            FlowDemand("E1", 0, MS_PER_HOUR, Fraction(11_000 * MS_PER_HOUR), 11_000, 0, 0),
            FlowDemand("E2", 0, MS_PER_HOUR, Fraction(11_000 * MS_PER_HOUR), 11_000, 1, 1),
            FlowDemand("E3", 0, MS_PER_HOUR, Fraction(11_000 * MS_PER_HOUR), 11_000, 2, 2),
        ]
        ready = select_ready_subset(slots, demands)
        self.assertEqual(ready, [0])

        alloc = solve_min_cost_schedule(slots, demands, ready)
        self.assertEqual(alloc[0][0], Fraction(11_000 * MS_PER_HOUR))
        self.assertEqual(alloc[0][1], Fraction(4_000 * MS_PER_HOUR))
        self.assertEqual(alloc[0][2], Fraction(0))


if __name__ == "__main__":
    unittest.main()
