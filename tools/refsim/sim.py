# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Simulation runner, invariant verifier, slack check, and +3% energy test."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Sequence

from .models import (
    MS_PER_MINUTE,
    RunResult,
    Scenario,
    SlackCheckResult,
    VanSpec,
)
from .policies import POLICY_NAMES, run_policy

DEFAULT_MIN_SLACK_MS: int = 5 * MS_PER_MINUTE
DEFAULT_SURGE_NUMERATOR: int = 103
DEFAULT_SURGE_DENOMINATOR: int = 100


@dataclass(frozen=True)
class SensitivityResult:
    """Comparison between baseline and +3% energy sensitivity run."""

    baseline: RunResult
    surged: RunResult
    ready_count_held: bool
    ready_set_held: bool


def scale_scenario_energy(
    scenario: Scenario,
    numerator: int = DEFAULT_SURGE_NUMERATOR,
    denominator: int = DEFAULT_SURGE_DENOMINATOR,
) -> Scenario:
    """Return a copy of scenario with each van's energy need scaled by numerator/denominator."""
    if numerator <= 0 or denominator <= 0:
        raise ValueError("Scaling numerator and denominator must be positive")
    scaled_vans = tuple(
        VanSpec(
            van_id=v.van_id,
            plug_in_ms=v.plug_in_ms,
            departure_ms=v.departure_ms,
            energy_needed_wh=(v.energy_needed_wh * numerator + denominator - 1) // denominator,
            max_power_w=v.max_power_w,
        )
        for v in scenario.vans
    )
    return Scenario(
        name=f"{scenario.name} (+3%)",
        description=scenario.description,
        vans=scaled_vans,
        site_limits=scenario.site_limits,
    )


def verify_invariants(scenario: Scenario, result: RunResult) -> None:
    """Assert site limits, per-charger limits, presence windows, and energy conservation."""
    van_map = {v.van_id: v for v in scenario.vans}
    delivered = {v.van_id: Fraction(0) for v in scenario.vans}

    for iv in result.timeline:
        if iv.end_ms <= iv.start_ms:
            raise AssertionError(f"Non-positive interval: {iv}")
        dt = iv.end_ms - iv.start_ms
        total_w = Fraction(0)
        for vid, p_w in iv.powers_w.items():
            van = van_map[vid]
            if p_w < 0 or p_w > van.max_power_w:
                raise AssertionError(
                    f"{vid} power {p_w} W outside [0, {van.max_power_w}] at [{iv.start_ms}, {iv.end_ms})"
                )
            if p_w > 0 and not (van.plug_in_ms <= iv.start_ms and iv.end_ms <= van.departure_ms):
                raise AssertionError(
                    f"{vid} charged outside plug-in window at [{iv.start_ms}, {iv.end_ms})"
                )
            total_w += p_w
            delivered[vid] += p_w * dt
        if total_w > iv.site_limit_w:
            raise AssertionError(
                f"Site limit exceeded at [{iv.start_ms}, {iv.end_ms}): {total_w} > {iv.site_limit_w}"
            )

    for outcome in result.outcomes:
        if delivered[outcome.van_id] != outcome.delivered_wms:
            raise AssertionError(
                f"{outcome.van_id} energy conservation mismatch: "
                f"{delivered[outcome.van_id]} != {outcome.delivered_wms}"
            )
        if outcome.delivered_wms < 0 or outcome.delivered_wms > outcome.needed_wms:
            raise AssertionError(
                f"{outcome.van_id} delivered energy out of bounds: {outcome.delivered_wms}"
            )


def check_slack(
    result: RunResult,
    min_slack_ms: int = DEFAULT_MIN_SLACK_MS,
) -> SlackCheckResult:
    """Check whether every ready van finishes at least min_slack_ms before departure."""
    violating: list[str] = []
    min_observed: Fraction | None = None

    for outcome in result.outcomes:
        if not outcome.ready:
            continue
        slack = outcome.slack_ms
        assert slack is not None
        if min_observed is None or slack < min_observed:
            min_observed = slack
        if slack < min_slack_ms:
            violating.append(outcome.van_id)

    return SlackCheckResult(
        min_required_slack_ms=min_slack_ms,
        passed=(len(violating) == 0),
        violating_vans=tuple(violating),
        min_observed_slack_ms=min_observed,
    )


def run_all_policies(
    scenario: Scenario,
    policies: Sequence[str] = POLICY_NAMES,
    *,
    update_interval_ms: int = MS_PER_MINUTE,
) -> dict[str, RunResult]:
    """Run all requested policies on scenario and verify all invariants."""
    results: dict[str, RunResult] = {}
    for name in policies:
        res = run_policy(scenario, name, update_interval_ms=update_interval_ms)
        verify_invariants(scenario, res)
        results[name] = res
    return results


def run_sensitivity_plus_3pct(
    scenario: Scenario,
    policy_name: str,
    *,
    update_interval_ms: int = MS_PER_MINUTE,
) -> SensitivityResult:
    """Run baseline and +3% energy scenario for a policy and compare ready outcomes."""
    baseline = run_policy(scenario, policy_name, update_interval_ms=update_interval_ms)
    verify_invariants(scenario, baseline)

    surged_scenario = scale_scenario_energy(scenario)
    surged = run_policy(surged_scenario, policy_name, update_interval_ms=update_interval_ms)
    verify_invariants(surged_scenario, surged)

    base_ready = {o.van_id for o in baseline.outcomes if o.ready}
    surged_ready = {o.van_id for o in surged.outcomes if o.ready}
    return SensitivityResult(
        baseline=baseline,
        surged=surged,
        ready_count_held=(surged.ready_count >= baseline.ready_count),
        ready_set_held=(base_ready <= surged_ready),
    )
