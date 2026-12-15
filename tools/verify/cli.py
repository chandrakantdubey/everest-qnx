# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""CLI entry point for the independent EVerest run verifier."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .checks import verify_run
from .models import VerifyReport, format_epoch_ms, format_fraction
from .parsers import load_verifier_spec, parse_everest_log, parse_mqtt_jsonl


def report_to_dict(report: VerifyReport) -> dict[str, object]:
    """Serialize a VerifyReport into the JSON schema defined in docs/verifier-spec.md."""
    site_v = sum(1 for v in report.violations if v.check == "site_limit")
    charger_v = sum(1 for v in report.violations if v.check == "charger_limits")
    return {
        "schema_version": "1.0",
        "scenario_name": report.scenario_name,
        "verdict": report.verdict,
        "checks": {
            "site_limit": {
                "passed": report.site_limit_passed,
                "violation_count": site_v,
            },
            "charger_limits": {
                "passed": report.charger_limits_passed,
                "violation_count": charger_v,
            },
            "vehicle_energy": {
                "passed": report.vehicle_energy_passed,
                "ready_count": report.ready_count,
                "total_vehicles": report.total_vehicles,
                "min_ready_count": report.min_ready_count,
            },
            "log_integrity": {
                "passed": report.log_integrity_passed,
                "error_count": report.error_log_count,
                "missing_chargers": list(report.missing_chargers),
            },
        },
        "vehicles": [
            {
                "van_id": v.van_id,
                "evse_id": v.evse_id,
                "needed_wh": format_fraction(v.needed_wh),
                "delivered_wh": format_fraction(v.delivered_wh),
                "shortfall_wh": format_fraction(v.shortfall_wh),
                "expected_ready": v.expected_ready,
                "ready": v.ready,
                "completion_ts": (
                    format_epoch_ms(v.completion_ms)
                    if v.completion_ms is not None
                    else None
                ),
                "slack_ms": str(v.slack_ms) if v.slack_ms is not None else None,
            }
            for v in report.vehicles
        ],
        "violations": [
            {
                "check": v.check,
                "ts": format_epoch_ms(v.ts_ms) if v.ts_ms is not None else None,
                "evse_id": v.evse_id,
                "van_id": v.van_id,
                "observed": v.observed,
                "limit": v.limit,
                "detail": v.detail,
            }
            for v in report.violations
        ],
        "metadata": dict(report.metadata),
    }


def _print_human_report(report: VerifyReport) -> None:
    print(f"Scenario: {report.scenario_name}")
    print(f"VERDICT: {report.verdict}")
    print(
        f"  site_limit:     {'PASS' if report.site_limit_passed else 'FAIL'} "
        f"({sum(1 for v in report.violations if v.check == 'site_limit')} violations)"
    )
    print(
        f"  charger_limits: {'PASS' if report.charger_limits_passed else 'FAIL'} "
        f"({sum(1 for v in report.violations if v.check == 'charger_limits')} violations)"
    )
    print(
        f"  vehicle_energy: {'PASS' if report.vehicle_energy_passed else 'FAIL'} "
        f"({report.ready_count}/{report.total_vehicles} ready, min {report.min_ready_count})"
    )
    print(
        f"  log_integrity:  {'PASS' if report.log_integrity_passed else 'FAIL'} "
        f"(errors={report.error_log_count}, missing={len(report.missing_chargers)})"
    )
    print("\nVehicles:")
    for v in report.vehicles:
        comp = format_epoch_ms(v.completion_ms) if v.completion_ms is not None else "-"
        slack = f"{v.slack_ms} ms" if v.slack_ms is not None else "-"
        print(
            f"  {v.van_id:<4} ({v.evse_id:<14}): ready={str(v.ready):<5} "
            f"delivered={format_fraction(v.delivered_wh)}/{format_fraction(v.needed_wh)} Wh "
            f"short={format_fraction(v.shortfall_wh)} Wh done={comp} slack={slack}"
        )
    if report.violations:
        print("\nViolations:")
        for viol in report.violations:
            ts = format_epoch_ms(viol.ts_ms) if viol.ts_ms is not None else "-"
            print(f"  [{viol.check}] {ts}: {viol.detail}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.verify",
        description="Independent verifier for EVerest MQTT telemetry and logs.",
    )
    parser.add_argument("--spec", required=True, help="Path to scenario expectation spec JSON.")
    parser.add_argument("--mqtt", required=True, help="Path to captured MQTT JSONL stream.")
    parser.add_argument("--log", help="Optional path to EVerest log file.")
    parser.add_argument("--commit-sha", help="Optional git commit SHA provenance metadata.")
    parser.add_argument("--qnx-version", help="Optional QNX SDP/target version metadata.")
    parser.add_argument("--qemu-cmd", help="Optional QEMU command line metadata.")
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    args = parser.parse_args(argv)

    try:
        spec = load_verifier_spec(Path(args.spec))
        telemetry = parse_mqtt_jsonl(
            Path(args.mqtt), nominal_voltage_v=spec.nominal_voltage_v
        )
        log_entries = parse_everest_log(Path(args.log)) if args.log else ()
    except (OSError, KeyError, ValueError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    metadata: dict[str, str] = {}
    if args.commit_sha:
        metadata["commit_sha"] = args.commit_sha
    if args.qnx_version:
        metadata["qnx_version"] = args.qnx_version
    if args.qemu_cmd:
        metadata["qemu_cmd"] = args.qemu_cmd

    report = verify_run(spec, telemetry, log_entries, metadata=metadata)
    if args.json:
        print(json.dumps(report_to_dict(report), indent=2))
    else:
        _print_human_report(report)
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
