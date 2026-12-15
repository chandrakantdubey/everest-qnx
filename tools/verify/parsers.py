# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Parsers for verifier expectation specs, EVerest MQTT captures, and EVerest logs."""

from __future__ import annotations

import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable

from .models import (
    ChargerSpec,
    EnforcedLimitSample,
    LogEntry,
    ParsedTelemetry,
    PowermeterSample,
    SessionEventSample,
    SessionInfoSample,
    SiteLimitWindow,
    VehicleExpectation,
    VerifierSpec,
    loads_exact_json,
    parse_rfc3339_ms,
    to_exact_fraction,
)

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_LOG_RE = re.compile(
    r"^(?:(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)\s+)?"
    r"\[?(?P<sev>VERB|DEBG|INFO|WARN|ERRO|CRIT)\]?\s+"
    r"(?:(?P<mod>[A-Za-z0-9_.:-]+)\s*[:|\]]?\s+)?"
    r"(?P<msg>.*)$"
)

_LEGACY_TOPIC_RE = re.compile(r"^everest_api/(?P<evse>[^/]+)/var/(?P<var>[^/]+)$")
_V1_TOPIC_RE = re.compile(
    r"^everest_api/1/evse_manager_consumer/(?P<evse>[^/]+)/e2m/(?P<var>[^/]+)$"
)
_INTERNAL_TOPIC_RE = re.compile(
    r"^everest_modules/(?P<evse>[^/]+)/impl/[^/]+/var/(?P<var>[^/]+)$"
)


def _parse_time_field(obj: dict[str, Any], key: str) -> int:
    ms_key = f"{key}_ms"
    if ms_key in obj:
        return int(obj[ms_key])
    if key in obj:
        return parse_rfc3339_ms(str(obj[key]))
    raise KeyError(f"Expected {ms_key!r} or {key!r} in {obj!r}")


def load_verifier_spec(path: str | Path) -> VerifierSpec:
    """Load a verifier expectation spec JSON file using exact arithmetic."""
    raw = loads_exact_json(Path(path).read_text(encoding="utf-8"))
    limits = tuple(
        SiteLimitWindow(
            start_ms=_parse_time_field(seg, "start"),
            end_ms=_parse_time_field(seg, "end"),
            limit_w=int(seg["limit_w"]),
        )
        for seg in raw["site_limits"]
    )
    chargers = tuple(
        ChargerSpec(
            evse_id=str(ch["evse_id"]),
            max_power_w=int(ch["max_power_w"]),
        )
        for ch in raw["chargers"]
    )
    vehicles = tuple(
        VehicleExpectation(
            van_id=str(v["van_id"]),
            evse_id=str(v["evse_id"]),
            plug_in_ms=_parse_time_field(v, "plug_in"),
            departure_ms=_parse_time_field(v, "departure"),
            energy_needed_wh=int(v["energy_needed_wh"]),
            max_power_w=int(v["max_power_w"]),
            expected_ready=bool(v.get("expected_ready", True)),
        )
        for v in raw["vehicles"]
    )
    return VerifierSpec(
        scenario_name=str(raw["scenario_name"]),
        site_limits=limits,
        chargers=chargers,
        vehicles=vehicles,
        nominal_voltage_v=int(raw.get("nominal_voltage_v", 230)),
        power_tolerance_w=int(raw.get("power_tolerance_w", 0)),
        transition_grace_ms=int(raw.get("transition_grace_ms", 0)),
        min_ready_count=(
            int(raw["min_ready_count"]) if raw.get("min_ready_count") is not None else None
        ),
        require_all_chargers_telemetry=bool(
            raw.get("require_all_chargers_telemetry", True)
        ),
        allow_error_logs=bool(raw.get("allow_error_logs", False)),
    )


def _match_topic(topic: str) -> tuple[str, str] | None:
    for regex in (_V1_TOPIC_RE, _LEGACY_TOPIC_RE, _INTERNAL_TOPIC_RE):
        m = regex.match(topic)
        if m:
            return m.group("evse"), m.group("var")
    return None


def _extract_record_ts_ms(record: dict[str, Any], payload: Any) -> int:
    if isinstance(payload, dict):
        if "timestamp" in payload and isinstance(payload["timestamp"], str):
            return parse_rfc3339_ms(payload["timestamp"])
        if "datetime" in payload and isinstance(payload["datetime"], str):
            return parse_rfc3339_ms(payload["datetime"])
    if "ts_ms" in record:
        return int(record["ts_ms"])
    if "ts" in record:
        return parse_rfc3339_ms(str(record["ts"]))
    raise ValueError(f"MQTT record missing timestamp: {record!r}")


def _parse_enforced_limit_w(
    limits_root_side: dict[str, Any], nominal_voltage_v: int
) -> Fraction | None:
    if "total_power_W" in limits_root_side and limits_root_side["total_power_W"] is not None:
        return to_exact_fraction(limits_root_side["total_power_W"]["value"])
    if (
        "ac_max_current_A" in limits_root_side
        and limits_root_side["ac_max_current_A"] is not None
    ):
        amps = to_exact_fraction(limits_root_side["ac_max_current_A"]["value"])
        phases = 3
        if (
            "ac_max_phase_count" in limits_root_side
            and limits_root_side["ac_max_phase_count"] is not None
        ):
            phases = int(limits_root_side["ac_max_phase_count"]["value"])
        return amps * phases * nominal_voltage_v
    return None


def parse_mqtt_jsonl(
    source: str | Path | Iterable[str],
    *,
    nominal_voltage_v: int = 230,
) -> ParsedTelemetry:
    """Parse newline-delimited JSON MQTT records from a file path or line iterable."""
    telemetry = ParsedTelemetry()
    if isinstance(source, (str, Path)):
        lines = Path(source).read_text(encoding="utf-8").splitlines()
    else:
        lines = list(source)

    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        record = loads_exact_json(stripped)
        if not isinstance(record, dict) or "topic" not in record or "payload" not in record:
            raise ValueError(f"Line {line_no}: expected JSON object with 'topic' and 'payload'")

        topic = str(record["topic"])
        payload = record["payload"]
        if isinstance(payload, str):
            try:
                payload = loads_exact_json(payload)
            except ValueError:
                pass

        if topic == "everest_api/connectors" and isinstance(payload, list):
            telemetry.connectors = tuple(str(x) for x in payload)
            continue

        matched = _match_topic(topic)
        if not matched or not isinstance(payload, dict):
            continue
        evse_id, var_name = matched
        ts_ms = _extract_record_ts_ms(record, payload)

        if var_name == "powermeter":
            energy_obj = payload.get("energy_Wh_import", {})
            energy_wh = to_exact_fraction(energy_obj["total"])
            power_obj = payload.get("power_W")
            if isinstance(power_obj, dict) and "total" in power_obj:
                power_w = to_exact_fraction(power_obj["total"])
            else:
                power_w = Fraction(0)
            telemetry.powermeter.setdefault(evse_id, []).append(
                PowermeterSample(
                    evse_id=evse_id,
                    ts_ms=ts_ms,
                    power_w=power_w,
                    energy_wh_import=energy_wh,
                    topic=topic,
                )
            )
        elif var_name == "enforced_limits":
            root_side = payload.get("limits_root_side", {})
            if isinstance(root_side, dict):
                limit_w = _parse_enforced_limit_w(root_side, nominal_voltage_v)
                if limit_w is not None:
                    valid_for_s = int(payload.get("valid_for", 0))
                    telemetry.enforced_limits.setdefault(evse_id, []).append(
                        EnforcedLimitSample(
                            evse_id=evse_id,
                            ts_ms=ts_ms,
                            power_w=limit_w,
                            valid_for_s=valid_for_s,
                            topic=topic,
                        )
                    )
        elif var_name == "session_info":
            charged = (
                to_exact_fraction(payload["charged_energy_wh"])
                if payload.get("charged_energy_wh") is not None
                else None
            )
            latest_w = (
                to_exact_fraction(payload["latest_total_w"])
                if payload.get("latest_total_w") is not None
                else None
            )
            telemetry.session_info.setdefault(evse_id, []).append(
                SessionInfoSample(
                    evse_id=evse_id,
                    ts_ms=ts_ms,
                    state=str(payload.get("state", "Unknown")),
                    charged_energy_wh=charged,
                    latest_total_w=latest_w,
                    permanent_fault=bool(payload.get("permanent_fault", False)),
                    topic=topic,
                )
            )
        elif var_name == "session_event":
            event_name = str(payload.get("event", ""))
            meter_wh: Fraction | None = None
            for block_key in ("transaction_started", "transaction_finished"):
                block = payload.get(block_key)
                if isinstance(block, dict):
                    mv = block.get("meter_value", {})
                    if isinstance(mv, dict) and "energy_Wh_import" in mv:
                        meter_wh = to_exact_fraction(mv["energy_Wh_import"]["total"])
                        break
            telemetry.session_events.setdefault(evse_id, []).append(
                SessionEventSample(
                    evse_id=evse_id,
                    ts_ms=ts_ms,
                    event=event_name,
                    meter_import_wh=meter_wh,
                    topic=topic,
                )
            )

    for samples in telemetry.powermeter.values():
        samples.sort(key=lambda s: s.ts_ms)
    for samples in telemetry.enforced_limits.values():
        samples.sort(key=lambda s: s.ts_ms)
    for samples in telemetry.session_info.values():
        samples.sort(key=lambda s: s.ts_ms)
    for samples in telemetry.session_events.values():
        samples.sort(key=lambda s: s.ts_ms)

    return telemetry


def parse_everest_log(source: str | Path | Iterable[str]) -> list[LogEntry]:
    """Parse EVerest console/file log lines, stripping ANSI colors."""
    if isinstance(source, (str, Path)):
        lines = Path(source).read_text(encoding="utf-8").splitlines()
    else:
        lines = list(source)

    entries: list[LogEntry] = []
    for raw in lines:
        clean = _ANSI_RE.sub("", raw).rstrip("\r\n")
        if not clean.strip():
            continue
        m = _LOG_RE.match(clean)
        if not m:
            entries.append(
                LogEntry(
                    ts_ms=None,
                    severity="INFO",
                    module="",
                    message=clean,
                    raw_line=clean,
                )
            )
            continue
        ts_str = m.group("ts")
        ts_ms = parse_rfc3339_ms(ts_str.replace(" ", "T") + "Z" if "T" not in ts_str and not ts_str.endswith("Z") else ts_str) if ts_str else None
        entries.append(
            LogEntry(
                ts_ms=ts_ms,
                severity=m.group("sev"),
                module=(m.group("mod") or "").strip(),
                message=m.group("msg").strip(),
                raw_line=clean,
            )
        )
    return entries
