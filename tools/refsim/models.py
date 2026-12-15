# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Data models and exact integer/rational unit helpers for refsim."""

from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

MS_PER_SECOND: int = 1_000
MS_PER_MINUTE: int = 60_000
MS_PER_HOUR: int = 3_600_000


def parse_time_ms(text: str) -> int:
    """Parse 'HH:MM' or 'HH:MM:SS' into integer milliseconds from 00:00:00."""
    parts = text.strip().split(":")
    if len(parts) == 2:
        hours, minutes = int(parts[0]), int(parts[1])
        seconds = 0
    elif len(parts) == 3:
        hours, minutes, seconds = int(parts[0]), int(parts[1]), int(parts[2])
    else:
        raise ValueError(f"Invalid time string: {text!r}")
    if hours < 0 or not (0 <= minutes < 60) or not (0 <= seconds < 60):
        raise ValueError(f"Time components out of range: {text!r}")
    return (hours * 3_600 + minutes * 60 + seconds) * MS_PER_SECOND


def format_time_ms(value: int | Fraction) -> str:
    """Format exact integer or rational milliseconds as HH:MM:SS (rounded down if fractional)."""
    total_ms = int(value)
    if total_ms < 0:
        return "-" + format_time_ms(-total_ms)
    total_s, rem_ms = divmod(total_ms, MS_PER_SECOND)
    hours, rem_s = divmod(total_s, 3_600)
    minutes, seconds = divmod(rem_s, 60)
    if rem_ms == 0 and value == total_ms:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{rem_ms:03d}"


def format_kwh(wms: int | Fraction) -> str:
    """Format W*ms energy exact value in kWh to 3 decimal places without floats."""
    # 1 Wh = 0.001 kWh = MS_PER_HOUR W*ms. Round to nearest Wh.
    frac = Fraction(wms, MS_PER_HOUR)
    wh = (frac.numerator * 2 + frac.denominator) // (2 * frac.denominator)
    sign = "-" if wh < 0 else ""
    wh = abs(wh)
    whole, frac_wh = divmod(wh, 1_000)
    return f"{sign}{whole}.{frac_wh:03d}"


def wms_to_wh_fraction(wms: int | Fraction) -> Fraction:
    """Convert W*ms to exact Wh Fraction."""
    return Fraction(wms, MS_PER_HOUR)


def wh_to_wms(wh: int) -> int:
    """Convert integer Wh to exact integer W*ms."""
    return wh * MS_PER_HOUR


@dataclass(frozen=True)
class VanSpec:
    """Immutable specification of one vehicle charging session."""

    van_id: str
    plug_in_ms: int
    departure_ms: int
    energy_needed_wh: int
    max_power_w: int

    def __post_init__(self) -> None:
        if self.departure_ms <= self.plug_in_ms:
            raise ValueError(f"{self.van_id}: departure_ms must exceed plug_in_ms")
        if self.energy_needed_wh < 0:
            raise ValueError(f"{self.van_id}: energy_needed_wh must be non-negative")
        if self.max_power_w < 0:
            raise ValueError(f"{self.van_id}: max_power_w must be non-negative")


@dataclass(frozen=True)
class LimitSegment:
    """Site power limit active over [start_ms, end_ms)."""

    start_ms: int
    end_ms: int
    limit_w: int

    def __post_init__(self) -> None:
        if self.end_ms <= self.start_ms:
            raise ValueError("LimitSegment end_ms must exceed start_ms")
        if self.limit_w < 0:
            raise ValueError("LimitSegment limit_w must be non-negative")


@dataclass(frozen=True)
class Scenario:
    """Complete scenario specification with integer W, Wh, and ms units."""

    name: str
    description: str
    vans: tuple[VanSpec, ...]
    site_limits: tuple[LimitSegment, ...]

    def __post_init__(self) -> None:
        if not self.vans:
            raise ValueError("Scenario must have at least one van")
        if not self.site_limits:
            raise ValueError("Scenario must have at least one site limit segment")
        ids = [v.van_id for v in self.vans]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate van_id in scenario")
        sorted_limits = sorted(self.site_limits, key=lambda seg: seg.start_ms)
        for prev, curr in zip(sorted_limits, sorted_limits[1:]):
            if prev.end_ms != curr.start_ms:
                raise ValueError("site_limits must form a contiguous non-overlapping timeline")
        min_plug = min(v.plug_in_ms for v in self.vans)
        max_dep = max(v.departure_ms for v in self.vans)
        if sorted_limits[0].start_ms > min_plug or sorted_limits[-1].end_ms < max_dep:
            raise ValueError("site_limits must cover all van plug-in to departure windows")

    def site_limit_at(self, time_ms: int | Fraction) -> int:
        """Return site limit in W at the given instant."""
        for seg in self.site_limits:
            if seg.start_ms <= time_ms < seg.end_ms:
                return seg.limit_w
        raise ValueError(f"Time {time_ms} outside scenario site_limits coverage")


@dataclass(frozen=True)
class VanOutcome:
    """Exact outcome for one van in a simulation run."""

    van_id: str
    plug_in_ms: int
    departure_ms: int
    needed_wms: int
    delivered_wms: Fraction
    completion_ms: Fraction | None
    ready: bool

    @property
    def shortfall_wms(self) -> Fraction:
        rem = Fraction(self.needed_wms) - self.delivered_wms
        return rem if rem > 0 else Fraction(0)

    @property
    def slack_ms(self) -> Fraction | None:
        if not self.ready or self.completion_ms is None:
            return None
        return Fraction(self.departure_ms) - self.completion_ms


@dataclass(frozen=True)
class IntervalAllocation:
    """Constant power allocation (exact W) over [start_ms, end_ms)."""

    start_ms: Fraction
    end_ms: Fraction
    site_limit_w: int
    powers_w: dict[str, Fraction]


@dataclass(frozen=True)
class RunResult:
    """Complete result of running one policy on one scenario."""

    scenario_name: str
    policy_name: str
    outcomes: tuple[VanOutcome, ...]
    timeline: tuple[IntervalAllocation, ...]

    @property
    def ready_count(self) -> int:
        return sum(1 for o in self.outcomes if o.ready)

    @property
    def total_vans(self) -> int:
        return len(self.outcomes)

    @property
    def total_delivered_wms(self) -> Fraction:
        return sum((o.delivered_wms for o in self.outcomes), Fraction(0))

    @property
    def total_needed_wms(self) -> int:
        return sum(o.needed_wms for o in self.outcomes)

    def outcome_for(self, van_id: str) -> VanOutcome:
        for o in self.outcomes:
            if o.van_id == van_id:
                return o
        raise KeyError(van_id)


@dataclass(frozen=True)
class SlackCheckResult:
    """Result of checking minimum per-van slack."""

    min_required_slack_ms: int
    passed: bool
    violating_vans: tuple[str, ...]
    min_observed_slack_ms: Fraction | None


def load_scenario(path: str | Path) -> Scenario:
    """Load a scenario JSON file into a Scenario object."""
    raw: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    vans = tuple(
        VanSpec(
            van_id=str(item["van_id"]),
            plug_in_ms=_parse_json_time(item, "plug_in"),
            departure_ms=_parse_json_time(item, "departure"),
            energy_needed_wh=int(item["energy_needed_wh"]),
            max_power_w=int(item["max_power_w"]),
        )
        for item in raw["vans"]
    )
    limits = tuple(
        LimitSegment(
            start_ms=_parse_json_time(seg, "start"),
            end_ms=_parse_json_time(seg, "end"),
            limit_w=int(seg["limit_w"]),
        )
        for seg in raw["site_limits"]
    )
    return Scenario(
        name=str(raw["name"]),
        description=str(raw.get("description", "")),
        vans=vans,
        site_limits=limits,
    )


def _parse_json_time(obj: dict[str, Any], prefix: str) -> int:
    ms_key = f"{prefix}_ms"
    if ms_key in obj:
        return int(obj[ms_key])
    if prefix in obj:
        return parse_time_ms(str(obj[prefix]))
    raise KeyError(f"Expected {ms_key!r} or {prefix!r} in {obj!r}")
