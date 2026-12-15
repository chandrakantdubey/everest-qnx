# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Scheduling policies for the independent reference simulator."""

from __future__ import annotations

from fractions import Fraction
from typing import Callable, Protocol

from .flow import (
    FlowDemand,
    FlowSlot,
    select_ready_subset,
    solve_min_cost_schedule,
)
from .models import (
    MS_PER_MINUTE,
    IntervalAllocation,
    RunResult,
    Scenario,
    VanOutcome,
    VanSpec,
    wh_to_wms,
)

POLICY_NAMES: tuple[str, ...] = (
    "fcfs",
    "edf",
    "even_split",
    "depot_ready",
    "oracle",
)


class _VanState:
    __slots__ = ("spec", "needed_wms", "delivered_wms", "completion_ms")

    def __init__(self, spec: VanSpec) -> None:
        self.spec = spec
        self.needed_wms: int = wh_to_wms(spec.energy_needed_wh)
        self.delivered_wms: Fraction = Fraction(0)
        self.completion_ms: Fraction | None = (
            Fraction(spec.plug_in_ms) if self.needed_wms == 0 else None
        )

    @property
    def remaining_wms(self) -> Fraction:
        rem = Fraction(self.needed_wms) - self.delivered_wms
        return rem if rem > 0 else Fraction(0)

    def is_active_at(self, time_ms: Fraction) -> bool:
        return (
            self.spec.plug_in_ms <= time_ms < self.spec.departure_ms
            and self.remaining_wms > 0
        )


def _greedy_allocate(
    ordered_active: list[_VanState],
    site_limit_w: int,
) -> dict[str, Fraction]:
    powers: dict[str, Fraction] = {}
    remaining_w = Fraction(site_limit_w)
    for st in ordered_active:
        alloc = min(Fraction(st.spec.max_power_w), remaining_w)
        powers[st.spec.van_id] = alloc
        remaining_w -= alloc
    return powers


def _fcfs_powers(active: list[_VanState], site_limit_w: int, van_order: dict[str, int]) -> dict[str, Fraction]:
    ordered = sorted(active, key=lambda s: (s.spec.plug_in_ms, van_order[s.spec.van_id]))
    return _greedy_allocate(ordered, site_limit_w)


def _edf_powers(active: list[_VanState], site_limit_w: int, van_order: dict[str, int]) -> dict[str, Fraction]:
    ordered = sorted(
        active,
        key=lambda s: (s.spec.departure_ms, s.spec.plug_in_ms, van_order[s.spec.van_id]),
    )
    return _greedy_allocate(ordered, site_limit_w)


def even_split_powers(active_specs: list[VanSpec], site_limit_w: int) -> dict[str, Fraction]:
    """Capped even split (water-filling), exact continuous limit of EVerest's round-robin slices."""
    if not active_specs or site_limit_w <= 0:
        return {v.van_id: Fraction(0) for v in active_specs}

    powers: dict[str, Fraction] = {}
    remaining_w = Fraction(site_limit_w)
    by_cap = sorted(active_specs, key=lambda v: v.max_power_w)
    remaining_count = len(by_cap)

    for idx, van in enumerate(by_cap):
        fair = remaining_w / remaining_count
        if van.max_power_w <= fair:
            alloc = Fraction(van.max_power_w)
            powers[van.van_id] = alloc
            remaining_w -= alloc
            remaining_count -= 1
        else:
            for tail in by_cap[idx:]:
                powers[tail.van_id] = fair
            break
    return powers


def even_split_sliced_powers(
    active_specs: list[VanSpec],
    site_limit_w: int,
    slice_w: int = 500,
    max_rounds: int = 100,
) -> dict[str, Fraction]:
    """Discrete slice round-robin model matching EVerest EnergyManager BrokerFastCharging."""
    powers: dict[str, int] = {v.van_id: 0 for v in active_specs}
    remaining_site = site_limit_w
    for _ in range(max_rounds):
        traded = False
        for v in active_specs:
            if remaining_site <= 0:
                break
            headroom = v.max_power_w - powers[v.van_id]
            if headroom <= 0:
                continue
            grant = min(slice_w, headroom, remaining_site)
            if grant > 0:
                powers[v.van_id] += grant
                remaining_site -= grant
                traded = True
        if not traded:
            break
    return {vid: Fraction(p) for vid, p in powers.items()}


def _build_slots(
    scenario: Scenario,
    start_ms: Fraction,
    end_ms: Fraction,
    extra_boundaries: list[Fraction],
) -> list[FlowSlot]:
    points: set[Fraction] = {start_ms, end_ms}
    for seg in scenario.site_limits:
        s = Fraction(seg.start_ms)
        e = Fraction(seg.end_ms)
        if start_ms < s < end_ms:
            points.add(s)
        if start_ms < e < end_ms:
            points.add(e)
    for b in extra_boundaries:
        if start_ms < b < end_ms:
            points.add(b)
    sorted_pts = sorted(points)
    return [
        FlowSlot(start_ms=t0, end_ms=t1, limit_w=scenario.site_limit_at(t0))
        for t0, t1 in zip(sorted_pts, sorted_pts[1:])
    ]


def _make_demands(
    states: list[_VanState],
    van_order: dict[str, int],
    t_now: Fraction,
) -> list[FlowDemand]:
    ordered = sorted(
        states,
        key=lambda s: (s.spec.departure_ms, s.spec.plug_in_ms, van_order[s.spec.van_id]),
    )

    def laxity_key(st: _VanState) -> tuple[Fraction, int, int, int]:
        if st.spec.max_power_w > 0:
            min_charge_ms = st.remaining_wms / st.spec.max_power_w
        else:
            min_charge_ms = Fraction(0)
        laxity = (Fraction(st.spec.departure_ms) - t_now) - min_charge_ms
        return (laxity, st.spec.departure_ms, st.spec.plug_in_ms, van_order[st.spec.van_id])

    laxity_ordered = sorted(ordered, key=laxity_key)
    laxity_rank = {st.spec.van_id: r for r, st in enumerate(laxity_ordered)}

    return [
        FlowDemand(
            van_id=st.spec.van_id,
            plug_in_ms=st.spec.plug_in_ms,
            departure_ms=st.spec.departure_ms,
            need_wms=st.remaining_wms,
            max_power_w=st.spec.max_power_w,
            departure_rank=rank,
            slot0_priority_rank=laxity_rank[st.spec.van_id],
        )
        for rank, st in enumerate(ordered)
    ]


class _PolicyStep(Protocol):
    def __call__(
        self,
        scenario: Scenario,
        states: dict[str, _VanState],
        active: list[_VanState],
        t_now: Fraction,
        next_boundary: Fraction,
        van_order: dict[str, int],
    ) -> tuple[dict[str, Fraction], Fraction]:
        ...


def _simulate_with_stepper(
    scenario: Scenario,
    policy_name: str,
    stepper: _PolicyStep,
) -> RunResult:
    van_order = {v.van_id: idx for idx, v in enumerate(scenario.vans)}
    states = {v.van_id: _VanState(v) for v in scenario.vans}

    # Global structural event boundaries (arrivals, departures, site limit changes).
    boundaries_set: set[Fraction] = set()
    for v in scenario.vans:
        boundaries_set.add(Fraction(v.plug_in_ms))
        boundaries_set.add(Fraction(v.departure_ms))
    for seg in scenario.site_limits:
        boundaries_set.add(Fraction(seg.start_ms))
        boundaries_set.add(Fraction(seg.end_ms))

    min_t = Fraction(min(v.plug_in_ms for v in scenario.vans))
    max_t = Fraction(max(v.departure_ms for v in scenario.vans))
    boundaries = sorted(b for b in boundaries_set if min_t <= b <= max_t)

    timeline: list[IntervalAllocation] = []
    t_now = min_t
    b_idx = 0

    while t_now < max_t:
        while b_idx < len(boundaries) and boundaries[b_idx] <= t_now:
            b_idx += 1
        next_boundary = boundaries[b_idx] if b_idx < len(boundaries) else max_t

        active = [states[v.van_id] for v in scenario.vans if states[v.van_id].is_active_at(t_now)]
        site_limit_w = scenario.site_limit_at(t_now)

        if not active or site_limit_w <= 0:
            powers = {v.van_id: Fraction(0) for v in scenario.vans}
            t_next = next_boundary
        else:
            powers_active, step_end = stepper(
                scenario, states, active, t_now, next_boundary, van_order
            )
            powers = {v.van_id: powers_active.get(v.van_id, Fraction(0)) for v in scenario.vans}

            # Advance at most until the earliest van completion.
            t_next = min(next_boundary, step_end)
            for st in active:
                p = powers[st.spec.van_id]
                if p > 0:
                    t_done = t_now + st.remaining_wms / p
                    if t_done < t_next:
                        t_next = t_done

        dt = t_next - t_now
        if dt <= 0:
            raise RuntimeError(f"Non-positive simulation step at {t_now}")

        for st in active:
            p = powers[st.spec.van_id]
            if p > 0:
                st.delivered_wms += p * dt
                if st.remaining_wms == 0 and st.completion_ms is None:
                    st.completion_ms = t_next

        timeline.append(
            IntervalAllocation(
                start_ms=t_now,
                end_ms=t_next,
                site_limit_w=site_limit_w,
                powers_w=powers,
            )
        )
        t_now = t_next

    outcomes = tuple(
        VanOutcome(
            van_id=v.van_id,
            plug_in_ms=v.plug_in_ms,
            departure_ms=v.departure_ms,
            needed_wms=states[v.van_id].needed_wms,
            delivered_wms=states[v.van_id].delivered_wms,
            completion_ms=states[v.van_id].completion_ms,
            ready=(states[v.van_id].remaining_wms == 0),
        )
        for v in scenario.vans
    )
    return RunResult(
        scenario_name=scenario.name,
        policy_name=policy_name,
        outcomes=outcomes,
        timeline=tuple(timeline),
    )


def _make_static_stepper(
    allocator: Callable[[list[_VanState], int, dict[str, int]], dict[str, Fraction]],
) -> _PolicyStep:
    def stepper(
        scenario: Scenario,
        states: dict[str, _VanState],
        active: list[_VanState],
        t_now: Fraction,
        next_boundary: Fraction,
        van_order: dict[str, int],
    ) -> tuple[dict[str, Fraction], Fraction]:
        site_limit_w = scenario.site_limit_at(t_now)
        return allocator(active, site_limit_w, van_order), next_boundary

    return stepper


def _make_depot_ready_stepper(update_interval_ms: int) -> _PolicyStep:
    def stepper(
        scenario: Scenario,
        states: dict[str, _VanState],
        active: list[_VanState],
        t_now: Fraction,
        next_boundary: Fraction,
        van_order: dict[str, int],
    ) -> tuple[dict[str, Fraction], Fraction]:
        horizon_end = Fraction(max(st.spec.departure_ms for st in active))

        # Fast path: if site limit never drops below sum of active max powers before
        # horizon_end, every active van can take its full max power immediately.
        total_demand_w = sum(st.spec.max_power_w for st in active)
        unconstrained = all(
            seg.limit_w >= total_demand_w
            for seg in scenario.site_limits
            if seg.end_ms > t_now and seg.start_ms < horizon_end
        )
        if unconstrained:
            return {st.spec.van_id: Fraction(st.spec.max_power_w) for st in active}, next_boundary

        dt = min(Fraction(update_interval_ms), next_boundary - t_now)
        slot0_end = t_now + dt
        extra = [slot0_end] + [Fraction(st.spec.departure_ms) for st in active]
        slots = _build_slots(scenario, t_now, horizon_end, extra)
        demands = _make_demands(active, van_order, t_now)
        ready_indices = select_ready_subset(slots, demands)
        alloc = solve_min_cost_schedule(
            slots, demands, ready_indices, prioritize_slot0_edf=True
        )
        powers = {
            demands[i].van_id: alloc[0][i] / slots[0].duration_ms
            for i in range(len(demands))
        }
        return powers, slot0_end

    return stepper


def _make_oracle_stepper(scenario: Scenario, update_interval_ms: int) -> _PolicyStep:
    # Oracle knows the full scenario (including future arrivals) up front, so the
    # optimal ready subset over the full horizon can be selected once at t_start.
    van_order = {v.van_id: idx for idx, v in enumerate(scenario.vans)}
    initial_states = [_VanState(v) for v in scenario.vans]
    t_start = Fraction(min(v.plug_in_ms for v in scenario.vans))
    t_end = Fraction(max(v.departure_ms for v in scenario.vans))
    full_boundaries: list[Fraction] = []
    for v in scenario.vans:
        full_boundaries.append(Fraction(v.plug_in_ms))
        full_boundaries.append(Fraction(v.departure_ms))
    full_slots = _build_slots(scenario, t_start, t_end, full_boundaries)
    full_demands = _make_demands(initial_states, van_order, t_start)
    oracle_ready_ids = {
        full_demands[i].van_id for i in select_ready_subset(full_slots, full_demands)
    }

    def stepper(
        scen: Scenario,
        states: dict[str, _VanState],
        active: list[_VanState],
        t_now: Fraction,
        next_boundary: Fraction,
        v_order: dict[str, int],
    ) -> tuple[dict[str, Fraction], Fraction]:
        known_vans = [
            st
            for st in states.values()
            if st.spec.departure_ms > t_now and st.remaining_wms > 0
        ]
        horizon_end = Fraction(max(st.spec.departure_ms for st in known_vans))
        dt = min(Fraction(update_interval_ms), next_boundary - t_now)
        slot0_end = t_now + dt

        extra = [slot0_end]
        for st in known_vans:
            extra.append(Fraction(st.spec.plug_in_ms))
            extra.append(Fraction(st.spec.departure_ms))
        slots = _build_slots(scen, t_now, horizon_end, extra)
        demands = _make_demands(known_vans, v_order, t_now)
        ready_indices = [
            i for i, d in enumerate(demands) if d.van_id in oracle_ready_ids
        ]
        alloc = solve_min_cost_schedule(
            slots, demands, ready_indices, prioritize_slot0_edf=True
        )
        powers = {
            demands[i].van_id: alloc[0][i] / slots[0].duration_ms
            for i in range(len(demands))
            if states[demands[i].van_id].is_active_at(t_now)
        }
        return powers, slot0_end

    return stepper


def run_policy(
    scenario: Scenario,
    policy_name: str,
    *,
    update_interval_ms: int = MS_PER_MINUTE,
) -> RunResult:
    """Run a named policy on the scenario with exact rational/integer arithmetic."""
    if update_interval_ms <= 0:
        raise ValueError("update_interval_ms must be positive")

    if policy_name == "fcfs":
        stepper = _make_static_stepper(_fcfs_powers)
    elif policy_name == "edf":
        stepper = _make_static_stepper(_edf_powers)
    elif policy_name == "even_split":
        stepper = _make_static_stepper(
            lambda active, limit, _: even_split_powers([s.spec for s in active], limit)
        )
    elif policy_name == "even_split_500w":
        stepper = _make_static_stepper(
            lambda active, limit, _: even_split_sliced_powers(
                [s.spec for s in active], limit, slice_w=500, max_rounds=100
            )
        )
    elif policy_name == "depot_ready":
        stepper = _make_depot_ready_stepper(update_interval_ms)
    elif policy_name == "oracle":
        stepper = _make_oracle_stepper(scenario, update_interval_ms)
    else:
        raise ValueError(f"Unknown policy: {policy_name!r}")

    return _simulate_with_stepper(scenario, policy_name, stepper)
