# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Data models and exact integer/rational helpers for tools.verify."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from typing import Any

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
MS_PER_SECOND: int = 1_000
MS_PER_HOUR: int = 3_600_000


def loads_exact_json(text: str) -> Any:
    """Parse JSON converting every floating number to an exact Fraction."""
    return json.loads(text, parse_float=Fraction, parse_int=int)


def to_exact_fraction(value: int | str | Fraction) -> Fraction:
    """Convert an int, string, or Fraction to Fraction without passing through float."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Fraction(value)
    if isinstance(value, str):
        return Fraction(value)
    raise TypeError(f"Unsupported non-exact numeric type: {type(value).__name__}")


def parse_rfc3339_ms(text: str) -> int:
    """Parse an RFC3339 UTC timestamp string into integer epoch milliseconds."""
    normalized = text.strip()
    if normalized.endswith("Z") or normalized.endswith("z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    delta = dt - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * MS_PER_SECOND + (
        delta.microseconds // 1_000
    )


def format_epoch_ms(epoch_ms: int) -> str:
    """Format integer epoch milliseconds as RFC3339 UTC."""
    dt = _EPOCH + timedelta(milliseconds=epoch_ms)
    if epoch_ms % MS_PER_SECOND == 0:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    ms = epoch_ms % MS_PER_SECOND
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + f".{ms:03d}Z"


def format_fraction(val: int | Fraction) -> str:
    """Format integer or Fraction cleanly as exact decimal or integer string."""
    frac = Fraction(val)
    if frac.denominator == 1:
        return str(frac.numerator)
    # Show rounded to 3 decimals if non-terminating, exact if integer.
    scaled = (abs(frac.numerator) * 1_000 * 2 + frac.denominator) // (
        2 * frac.denominator
    )
    sign = "-" if frac.numerator < 0 else ""
    whole, rem = divmod(scaled, 1_000)
    return f"{sign}{whole}.{rem:03d}"


@dataclass(frozen=True)
class SiteLimitWindow:
    start_ms: int
    end_ms: int
    limit_w: int

    def __post_init__(self) -> None:
        if self.end_ms <= self.start_ms:
            raise ValueError("SiteLimitWindow end_ms must exceed start_ms")
        if self.limit_w < 0:
            raise ValueError("SiteLimitWindow limit_w must be non-negative")


@dataclass(frozen=True)
class ChargerSpec:
    evse_id: str
    max_power_w: int

    def __post_init__(self) -> None:
        if self.max_power_w < 0:
            raise ValueError(f"{self.evse_id}: max_power_w must be non-negative")


@dataclass(frozen=True)
class VehicleExpectation:
    van_id: str
    evse_id: str
    plug_in_ms: int
    departure_ms: int
    energy_needed_wh: int
    max_power_w: int
    expected_ready: bool = True

    def __post_init__(self) -> None:
        if self.departure_ms <= self.plug_in_ms:
            raise ValueError(f"{self.van_id}: departure_ms must exceed plug_in_ms")
        if self.energy_needed_wh < 0 or self.max_power_w < 0:
            raise ValueError(f"{self.van_id}: energy/power limits must be non-negative")


@dataclass(frozen=True)
class VerifierSpec:
    scenario_name: str
    site_limits: tuple[SiteLimitWindow, ...]
    chargers: tuple[ChargerSpec, ...]
    vehicles: tuple[VehicleExpectation, ...]
    nominal_voltage_v: int = 230
    power_tolerance_w: int = 0
    transition_grace_ms: int = 0
    min_ready_count: int | None = None
    require_all_chargers_telemetry: bool = True
    allow_error_logs: bool = False

    def __post_init__(self) -> None:
        if not self.site_limits:
            raise ValueError("VerifierSpec requires at least one site_limits window")
        if not self.chargers:
            raise ValueError("VerifierSpec requires at least one charger")
        sorted_limits = sorted(self.site_limits, key=lambda w: w.start_ms)
        for prev, curr in zip(sorted_limits, sorted_limits[1:]):
            if prev.end_ms != curr.start_ms:
                raise ValueError("site_limits must be contiguous")
        charger_ids = {c.evse_id for c in self.chargers}
        for v in self.vehicles:
            if v.evse_id not in charger_ids:
                raise ValueError(f"{v.van_id} references unknown evse_id {v.evse_id!r}")

    @property
    def effective_min_ready_count(self) -> int:
        if self.min_ready_count is not None:
            return self.min_ready_count
        return sum(1 for v in self.vehicles if v.expected_ready)

    def site_limit_at(self, ts_ms: int) -> int | None:
        for seg in self.site_limits:
            if seg.start_ms <= ts_ms < seg.end_ms:
                return seg.limit_w
        return None


@dataclass(frozen=True)
class PowermeterSample:
    evse_id: str
    ts_ms: int
    power_w: Fraction
    energy_wh_import: Fraction
    topic: str


@dataclass(frozen=True)
class EnforcedLimitSample:
    evse_id: str
    ts_ms: int
    power_w: Fraction
    valid_for_s: int
    topic: str


@dataclass(frozen=True)
class SessionInfoSample:
    evse_id: str
    ts_ms: int
    state: str
    charged_energy_wh: Fraction | None
    latest_total_w: Fraction | None
    permanent_fault: bool
    topic: str


@dataclass(frozen=True)
class SessionEventSample:
    evse_id: str
    ts_ms: int
    event: str
    meter_import_wh: Fraction | None
    topic: str


@dataclass(frozen=True)
class LogEntry:
    ts_ms: int | None
    severity: str
    module: str
    message: str
    raw_line: str


@dataclass
class ParsedTelemetry:
    connectors: tuple[str, ...] = ()
    powermeter: dict[str, list[PowermeterSample]] = field(default_factory=dict)
    enforced_limits: dict[str, list[EnforcedLimitSample]] = field(default_factory=dict)
    session_info: dict[str, list[SessionInfoSample]] = field(default_factory=dict)
    session_events: dict[str, list[SessionEventSample]] = field(default_factory=dict)


@dataclass(frozen=True)
class Violation:
    check: str
    ts_ms: int | None
    evse_id: str | None
    van_id: str | None
    observed: str
    limit: str
    detail: str


@dataclass(frozen=True)
class VehicleReport:
    van_id: str
    evse_id: str
    needed_wh: Fraction
    delivered_wh: Fraction
    shortfall_wh: Fraction
    expected_ready: bool
    ready: bool
    completion_ms: int | None
    slack_ms: int | None


@dataclass(frozen=True)
class VerifyReport:
    scenario_name: str
    verdict: str  # "PASS" or "FAIL"
    site_limit_passed: bool
    charger_limits_passed: bool
    vehicle_energy_passed: bool
    log_integrity_passed: bool
    ready_count: int
    total_vehicles: int
    min_ready_count: int
    missing_chargers: tuple[str, ...]
    error_log_count: int
    vehicles: tuple[VehicleReport, ...]
    violations: tuple[Violation, ...]
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.verdict == "PASS"
