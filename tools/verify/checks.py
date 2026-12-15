# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Independent verification checks on EVerest MQTT telemetry and logs."""

from __future__ import annotations

from fractions import Fraction
from typing import Sequence

from .models import (
    LogEntry,
    ParsedTelemetry,
    PowermeterSample,
    VehicleExpectation,
    VehicleReport,
    VerifierSpec,
    VerifyReport,
    Violation,
    format_epoch_ms,
    format_fraction,
)


def _in_transition_grace(spec: VerifierSpec, ts_ms: int) -> bool:
    if spec.transition_grace_ms <= 0:
        return False
    limits = spec.site_limits
    for prev, curr in zip(limits, limits[1:]):
        if curr.limit_w < prev.limit_w:
            if curr.start_ms <= ts_ms < curr.start_ms + spec.transition_grace_ms:
                return True
    return False


def check_site_limits(
    spec: VerifierSpec, telemetry: ParsedTelemetry
) -> tuple[bool, list[Violation]]:
    """Verify sum of active charger power never exceeds active site limit."""
    violations: list[Violation] = []
    charger_ids = [c.evse_id for c in spec.chargers]

    event_times: set[int] = set()
    for seg in spec.site_limits:
        event_times.add(seg.start_ms)
        event_times.add(seg.end_ms)
    for cid in charger_ids:
        for s in telemetry.powermeter.get(cid, ()):
            event_times.add(s.ts_ms)

    min_t = spec.site_limits[0].start_ms
    max_t = spec.site_limits[-1].end_ms
    points = sorted(t for t in event_times if min_t <= t <= max_t)

    # Zero-order hold sweep across all chargers.
    idx_map = {cid: 0 for cid in charger_ids}
    latest: dict[str, PowermeterSample | None] = {cid: None for cid in charger_ids}

    for cid in charger_ids:
        samples = telemetry.powermeter.get(cid, ())
        while idx_map[cid] < len(samples) and samples[idx_map[cid]].ts_ms < min_t:
            latest[cid] = samples[idx_map[cid]]
            idx_map[cid] += 1

    for t in points[:-1]:
        for cid in charger_ids:
            samples = telemetry.powermeter.get(cid, ())
            while idx_map[cid] < len(samples) and samples[idx_map[cid]].ts_ms <= t:
                latest[cid] = samples[idx_map[cid]]
                idx_map[cid] += 1

        limit_w = spec.site_limit_at(t)
        if limit_w is None or _in_transition_grace(spec, t):
            continue

        total_w = sum(
            (latest[cid].power_w for cid in charger_ids if latest[cid] is not None),
            Fraction(0),
        )
        if total_w > limit_w + spec.power_tolerance_w:
            violations.append(
                Violation(
                    check="site_limit",
                    ts_ms=t,
                    evse_id=None,
                    van_id=None,
                    observed=f"{format_fraction(total_w)} W",
                    limit=f"{limit_w + spec.power_tolerance_w} W",
                    detail=(
                        f"Site power {format_fraction(total_w)} W exceeds "
                        f"limit {limit_w} W at {format_epoch_ms(t)}"
                    ),
                )
            )

    # Cross-check EnforcedLimits commands if present.
    if any(telemetry.enforced_limits.get(cid) for cid in charger_ids):
        enf_times: set[int] = {seg.start_ms for seg in spec.site_limits}
        for cid in charger_ids:
            for e in telemetry.enforced_limits.get(cid, ()):
                enf_times.add(e.ts_ms)
        enf_points = sorted(t for t in enf_times if min_t <= t < max_t)
        e_idx = {cid: 0 for cid in charger_ids}
        e_latest: dict[str, tuple[Fraction, int] | None] = {cid: None for cid in charger_ids}
        for t in enf_points:
            for cid in charger_ids:
                es = telemetry.enforced_limits.get(cid, ())
                while e_idx[cid] < len(es) and es[e_idx[cid]].ts_ms <= t:
                    sample = es[e_idx[cid]]
                    expiry = (
                        sample.ts_ms + sample.valid_for_s * 1_000
                        if sample.valid_for_s > 0
                        else max_t + 1
                    )
                    e_latest[cid] = (sample.power_w, expiry)
                    e_idx[cid] += 1
            limit_w = spec.site_limit_at(t)
            if limit_w is None or _in_transition_grace(spec, t):
                continue
            enf_sum = Fraction(0)
            for cid in charger_ids:
                item = e_latest[cid]
                if item is not None and t < item[1]:
                    enf_sum += item[0]
            if enf_sum > limit_w + spec.power_tolerance_w:
                violations.append(
                    Violation(
                        check="site_limit",
                        ts_ms=t,
                        evse_id=None,
                        van_id=None,
                        observed=f"{format_fraction(enf_sum)} W (enforced)",
                        limit=f"{limit_w + spec.power_tolerance_w} W",
                        detail=(
                            f"Sum of enforced_limits {format_fraction(enf_sum)} W exceeds "
                            f"limit {limit_w} W at {format_epoch_ms(t)}"
                        ),
                    )
                )

    return (len(violations) == 0), violations


def _active_vehicle_at(
    vehicles: Sequence[VehicleExpectation], evse_id: str, ts_ms: int
) -> VehicleExpectation | None:
    for v in vehicles:
        if v.evse_id == evse_id and v.plug_in_ms <= ts_ms < v.departure_ms:
            return v
    return None


def check_charger_limits(
    spec: VerifierSpec, telemetry: ParsedTelemetry
) -> tuple[bool, list[Violation]]:
    """Verify per-charger limits, presence windows, and non-decreasing meter energy."""
    violations: list[Violation] = []
    charger_map = {c.evse_id: c for c in spec.chargers}

    for evse_id, charger in charger_map.items():
        samples = telemetry.powermeter.get(evse_id, ())
        prev_energy: Fraction | None = None
        for sample in samples:
            if sample.power_w < 0:
                violations.append(
                    Violation(
                        check="charger_limits",
                        ts_ms=sample.ts_ms,
                        evse_id=evse_id,
                        van_id=None,
                        observed=f"{format_fraction(sample.power_w)} W",
                        limit=">= 0 W",
                        detail=f"{evse_id}: negative import power at {format_epoch_ms(sample.ts_ms)}",
                    )
                )

            if prev_energy is not None and sample.energy_wh_import < prev_energy:
                violations.append(
                    Violation(
                        check="charger_limits",
                        ts_ms=sample.ts_ms,
                        evse_id=evse_id,
                        van_id=None,
                        observed=f"{format_fraction(sample.energy_wh_import)} Wh",
                        limit=f">= {format_fraction(prev_energy)} Wh",
                        detail=(
                            f"{evse_id}: meter energy decreased from "
                            f"{format_fraction(prev_energy)} to {format_fraction(sample.energy_wh_import)} Wh"
                        ),
                    )
                )
            prev_energy = sample.energy_wh_import

            active_van = _active_vehicle_at(spec.vehicles, evse_id, sample.ts_ms)
            if active_van is None:
                eff_max_w = 0
                van_id = None
            else:
                eff_max_w = min(charger.max_power_w, active_van.max_power_w)
                van_id = active_van.van_id

            if sample.power_w > eff_max_w + spec.power_tolerance_w:
                violations.append(
                    Violation(
                        check="charger_limits",
                        ts_ms=sample.ts_ms,
                        evse_id=evse_id,
                        van_id=van_id,
                        observed=f"{format_fraction(sample.power_w)} W",
                        limit=f"{eff_max_w + spec.power_tolerance_w} W",
                        detail=(
                            f"{evse_id}"
                            + (f" ({van_id})" if van_id else " (unoccupied)")
                            + f": power {format_fraction(sample.power_w)} W exceeds limit "
                            f"{eff_max_w} W at {format_epoch_ms(sample.ts_ms)}"
                        ),
                    )
                )

    return (len(violations) == 0), violations


def check_vehicle_energy(
    spec: VerifierSpec, telemetry: ParsedTelemetry
) -> tuple[bool, list[VehicleReport], list[Violation]]:
    """Verify each vehicle receives its target energy before its departure time."""
    reports: list[VehicleReport] = []
    violations: list[Violation] = []

    for v in spec.vehicles:
        pm_samples = telemetry.powermeter.get(v.evse_id, ())
        tx_starts = [
            ev
            for ev in telemetry.session_events.get(v.evse_id, ())
            if ev.event == "TransactionStarted"
            and ev.meter_import_wh is not None
            and v.plug_in_ms <= ev.ts_ms <= v.departure_ms
        ]

        before_or_at_plug = [s for s in pm_samples if s.ts_ms <= v.plug_in_ms]
        in_window = [s for s in pm_samples if v.plug_in_ms <= s.ts_ms <= v.departure_ms]

        if before_or_at_plug:
            start_energy = before_or_at_plug[-1].energy_wh_import
        elif tx_starts:
            assert tx_starts[0].meter_import_wh is not None
            start_energy = tx_starts[0].meter_import_wh
        elif in_window:
            start_energy = in_window[0].energy_wh_import
        else:
            start_energy = None

        end_energy: Fraction | None = None
        if in_window:
            end_energy = in_window[-1].energy_wh_import
        elif before_or_at_plug:
            end_energy = before_or_at_plug[-1].energy_wh_import

        delivered_wh = Fraction(0)
        completion_ms: int | None = None

        if start_energy is not None and end_energy is not None:
            delivered_wh = max(Fraction(0), end_energy - start_energy)
            for s in in_window:
                if s.energy_wh_import - start_energy >= v.energy_needed_wh:
                    completion_ms = s.ts_ms
                    break
        else:
            # Fallback to session_info.charged_energy_wh if powermeter stream is absent.
            si_in_win = [
                si
                for si in telemetry.session_info.get(v.evse_id, ())
                if v.plug_in_ms <= si.ts_ms <= v.departure_ms
                and si.charged_energy_wh is not None
            ]
            if si_in_win:
                delivered_wh = max(Fraction(0), si_in_win[-1].charged_energy_wh or Fraction(0))
                for si in si_in_win:
                    if (si.charged_energy_wh or Fraction(0)) >= v.energy_needed_wh:
                        completion_ms = si.ts_ms
                        break

        needed_wh = Fraction(v.energy_needed_wh)
        shortfall_wh = max(Fraction(0), needed_wh - delivered_wh)
        ready = delivered_wh >= needed_wh
        slack_ms = (
            (v.departure_ms - completion_ms)
            if (ready and completion_ms is not None)
            else None
        )

        reports.append(
            VehicleReport(
                van_id=v.van_id,
                evse_id=v.evse_id,
                needed_wh=needed_wh,
                delivered_wh=delivered_wh,
                shortfall_wh=shortfall_wh,
                expected_ready=v.expected_ready,
                ready=ready,
                completion_ms=completion_ms,
                slack_ms=slack_ms,
            )
        )

        if v.expected_ready and not ready:
            violations.append(
                Violation(
                    check="vehicle_energy",
                    ts_ms=v.departure_ms,
                    evse_id=v.evse_id,
                    van_id=v.van_id,
                    observed=f"{format_fraction(delivered_wh)} Wh",
                    limit=f"{v.energy_needed_wh} Wh by {format_epoch_ms(v.departure_ms)}",
                    detail=(
                        f"{v.van_id} on {v.evse_id}: delivered {format_fraction(delivered_wh)} Wh "
                        f"of {v.energy_needed_wh} Wh by departure {format_epoch_ms(v.departure_ms)} "
                        f"(shortfall {format_fraction(shortfall_wh)} Wh)"
                    ),
                )
            )

    ready_count = sum(1 for r in reports if r.ready)
    min_req = spec.effective_min_ready_count
    if ready_count < min_req:
        violations.append(
            Violation(
                check="vehicle_energy",
                ts_ms=None,
                evse_id=None,
                van_id=None,
                observed=f"{ready_count}/{len(reports)} ready",
                limit=f">= {min_req}/{len(reports)} ready",
                detail=f"Ready vehicle count {ready_count} below required minimum {min_req}",
            )
        )

    return (len(violations) == 0), reports, violations


def check_log_integrity(
    spec: VerifierSpec,
    telemetry: ParsedTelemetry,
    log_entries: Sequence[LogEntry],
) -> tuple[bool, list[str], int, list[Violation]]:
    """Verify telemetry coverage per charger and absence of ERRO/CRIT faults."""
    violations: list[Violation] = []
    missing_chargers: list[str] = []

    if spec.require_all_chargers_telemetry:
        for ch in spec.chargers:
            has_pm = len(telemetry.powermeter.get(ch.evse_id, ())) > 0
            has_si = len(telemetry.session_info.get(ch.evse_id, ())) > 0
            if not (has_pm or has_si):
                missing_chargers.append(ch.evse_id)
                violations.append(
                    Violation(
                        check="log_integrity",
                        ts_ms=None,
                        evse_id=ch.evse_id,
                        van_id=None,
                        observed="0 samples",
                        limit=">= 1 telemetry sample",
                        detail=f"Missing powermeter/session telemetry for charger {ch.evse_id}",
                    )
                )

    error_count = 0
    if not spec.allow_error_logs:
        for entry in log_entries:
            if entry.severity in ("ERRO", "CRIT"):
                error_count += 1
                violations.append(
                    Violation(
                        check="log_integrity",
                        ts_ms=entry.ts_ms,
                        evse_id=None,
                        van_id=None,
                        observed=entry.severity,
                        limit="no ERRO/CRIT log entries",
                        detail=f"{entry.severity} [{entry.module}]: {entry.message}",
                    )
                )
        for evse_id, samples in telemetry.session_info.items():
            for s in samples:
                if s.permanent_fault:
                    error_count += 1
                    violations.append(
                        Violation(
                            check="log_integrity",
                            ts_ms=s.ts_ms,
                            evse_id=evse_id,
                            van_id=None,
                            observed="permanent_fault=true",
                            limit="permanent_fault=false",
                            detail=f"{evse_id}: session_info reported permanent_fault at {format_epoch_ms(s.ts_ms)}",
                        )
                    )
                    break

    return (len(violations) == 0), missing_chargers, error_count, violations


def verify_run(
    spec: VerifierSpec,
    telemetry: ParsedTelemetry,
    log_entries: Sequence[LogEntry] = (),
    *,
    metadata: dict[str, str] | None = None,
) -> VerifyReport:
    """Execute all four verification checks and produce an aggregate PASS/FAIL report."""
    site_ok, site_v = check_site_limits(spec, telemetry)
    charger_ok, charger_v = check_charger_limits(spec, telemetry)
    vehicle_ok, vehicle_reports, vehicle_v = check_vehicle_energy(spec, telemetry)
    log_ok, missing_chargers, error_count, log_v = check_log_integrity(
        spec, telemetry, log_entries
    )

    all_violations = tuple([*site_v, *charger_v, *vehicle_v, *log_v])
    all_passed = site_ok and charger_ok and vehicle_ok and log_ok
    ready_count = sum(1 for r in vehicle_reports if r.ready)

    return VerifyReport(
        scenario_name=spec.scenario_name,
        verdict="PASS" if all_passed else "FAIL",
        site_limit_passed=site_ok,
        charger_limits_passed=charger_ok,
        vehicle_energy_passed=vehicle_ok,
        log_integrity_passed=log_ok,
        ready_count=ready_count,
        total_vehicles=len(vehicle_reports),
        min_ready_count=spec.effective_min_ready_count,
        missing_chargers=tuple(missing_chargers),
        error_log_count=error_count,
        vehicles=tuple(vehicle_reports),
        violations=all_violations,
        metadata=dict(metadata or {}),
    )
