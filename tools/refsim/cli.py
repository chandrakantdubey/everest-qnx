# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Command-line runner for the independent depot charging reference simulator."""

from __future__ import annotations

import argparse
import json
import sys
from fractions import Fraction
from pathlib import Path
from typing import Sequence

from .models import (
    MS_PER_MINUTE,
    MS_PER_SECOND,
    RunResult,
    format_kwh,
    format_time_ms,
    load_scenario,
)
from .policies import POLICY_NAMES
from .sim import (
    DEFAULT_MIN_SLACK_MS,
    check_slack,
    run_all_policies,
    run_sensitivity_plus_3pct,
)

SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios"
DEFAULT_SCENARIO_FILES: tuple[str, ...] = ("s1a.json", "s1b.json", "s2a.json", "s2b.json")


def _format_slack(slack_ms: Fraction | None) -> str:
    if slack_ms is None:
        return "-"
    # Round to nearest 0.1 min without float.
    tenths = (slack_ms.numerator * 10 * 2 + slack_ms.denominator * MS_PER_MINUTE) // (
        2 * slack_ms.denominator * MS_PER_MINUTE
    )
    whole, frac = divmod(tenths, 10)
    return f"{whole}.{frac}m"


def _outcome_summary(res: RunResult) -> str:
    shortfalls = [
        f"{o.van_id} short {format_kwh(o.shortfall_wms)} kWh"
        for o in res.outcomes
        if not o.ready
    ]
    base = f"{res.ready_count}/{res.total_vans}"
    if not shortfalls:
        return base
    return f"{base} ({'; '.join(shortfalls)})"


def _build_json_payload(
    scenario_paths: Sequence[Path],
    policies: Sequence[str],
    update_interval_ms: int,
    min_slack_ms: int,
) -> list[dict[str, object]]:
    payload: list[dict[str, object]] = []
    for path in scenario_paths:
        scen = load_scenario(path)
        results = run_all_policies(scen, policies, update_interval_ms=update_interval_ms)
        policy_entries: dict[str, object] = {}
        for name in policies:
            res = results[name]
            slack = check_slack(res, min_slack_ms=min_slack_ms)
            sens = run_sensitivity_plus_3pct(scen, name, update_interval_ms=update_interval_ms)
            policy_entries[name] = {
                "ready_count": res.ready_count,
                "total_vans": res.total_vans,
                "slack_check": {
                    "min_required_ms": min_slack_ms,
                    "passed": slack.passed,
                    "violating_vans": list(slack.violating_vans),
                    "min_observed_ms": (
                        str(slack.min_observed_slack_ms)
                        if slack.min_observed_slack_ms is not None
                        else None
                    ),
                },
                "plus_3pct_test": {
                    "surged_ready_count": sens.surged.ready_count,
                    "ready_count_held": sens.ready_count_held,
                    "ready_set_held": sens.ready_set_held,
                },
                "outcomes": [
                    {
                        "van_id": o.van_id,
                        "ready": o.ready,
                        "delivered_kwh": format_kwh(o.delivered_wms),
                        "shortfall_kwh": format_kwh(o.shortfall_wms),
                        "completion_time": (
                            format_time_ms(o.completion_ms)
                            if o.completion_ms is not None
                            else None
                        ),
                        "slack_ms": str(o.slack_ms) if o.slack_ms is not None else None,
                    }
                    for o in res.outcomes
                ],
            }
        payload.append(
            {
                "scenario": scen.name,
                "description": scen.description,
                "policies": policy_entries,
            }
        )
    return payload


def _print_table(
    scenario_paths: Sequence[Path],
    policies: Sequence[str],
    update_interval_ms: int,
    min_slack_ms: int,
    show_details: bool,
) -> None:
    header = ["Scenario", *policies, "DepotReady slack>=5m", "DepotReady +3%"]
    rows: list[list[str]] = []

    all_runs = []
    for path in scenario_paths:
        scen = load_scenario(path)
        results = run_all_policies(scen, policies, update_interval_ms=update_interval_ms)
        all_runs.append((scen, results))

        row = [scen.name]
        for p in policies:
            row.append(_outcome_summary(results[p]))

        if "depot_ready" in results:
            dr_res = results["depot_ready"]
            sl = check_slack(dr_res, min_slack_ms=min_slack_ms)
            if sl.passed and dr_res.ready_count == dr_res.total_vans:
                sl_text = f"PASS (min {_format_slack(sl.min_observed_slack_ms)})"
            elif sl.passed:
                sl_text = f"READY PASS (min {_format_slack(sl.min_observed_slack_ms)}; partial)"
            else:
                sl_text = (
                    f"FAIL ({','.join(sl.violating_vans)}; "
                    f"min {_format_slack(sl.min_observed_slack_ms)})"
                )
            sens = run_sensitivity_plus_3pct(
                scen, "depot_ready", update_interval_ms=update_interval_ms
            )
            sens_text = (
                f"{'PASS' if sens.ready_count_held else 'FAIL'} "
                f"({sens.surged.ready_count}/{sens.surged.total_vans})"
            )
        else:
            sl_text = "-"
            sens_text = "-"
        row.extend([sl_text, sens_text])
        rows.append(row)

    widths = [max(len(header[i]), *(len(r[i]) for r in rows)) for i in range(len(header))]
    fmt = " | ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*header))
    print("-+-".join("-" * w for w in widths))
    for r in rows:
        print(fmt.format(*r))

    if show_details:
        for scen, results in all_runs:
            print(f"\n=== {scen.name}: {scen.description} ===")
            for p in policies:
                res = results[p]
                sl = check_slack(res, min_slack_ms=min_slack_ms)
                sens = run_sensitivity_plus_3pct(
                    scen, p, update_interval_ms=update_interval_ms
                )
                print(
                    f"  [{p}] ready={res.ready_count}/{res.total_vans} | "
                    f"slack_ok={sl.passed} (min={_format_slack(sl.min_observed_slack_ms)}) | "
                    f"+3%={sens.surged.ready_count}/{sens.surged.total_vans} "
                    f"({'held' if sens.ready_count_held else 'dropped'})"
                )
                for o in res.outcomes:
                    comp = (
                        format_time_ms(o.completion_ms)
                        if o.completion_ms is not None
                        else "-"
                    )
                    print(
                        f"    {o.van_id}: ready={str(o.ready):<5} "
                        f"delivered={format_kwh(o.delivered_wms)} kWh  "
                        f"short={format_kwh(o.shortfall_wms)} kWh  "
                        f"done={comp:<12} slack={_format_slack(o.slack_ms)}"
                    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.refsim",
        description="Exact-arithmetic depot EV charging reference simulator.",
    )
    parser.add_argument(
        "--scenario",
        action="append",
        dest="scenarios",
        help="Path to scenario JSON file (repeatable; defaults to S1-A, S1-B, S2-A, S2-B).",
    )
    parser.add_argument(
        "--policy",
        action="append",
        dest="policies",
        choices=[*POLICY_NAMES, "even_split_500w"],
        help="Policy to run (repeatable; defaults to all 5 core policies).",
    )
    parser.add_argument(
        "--update-interval-ms",
        type=int,
        default=MS_PER_MINUTE,
        help=f"DepotReady/Oracle re-solve interval in ms (default: {MS_PER_MINUTE}).",
    )
    parser.add_argument(
        "--min-slack-ms",
        type=int,
        default=DEFAULT_MIN_SLACK_MS,
        help=f"Minimum required slack per ready van in ms (default: {DEFAULT_MIN_SLACK_MS}).",
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help="Print per-van breakdown for every scenario and policy.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results as JSON.",
    )
    args = parser.parse_args(argv)

    scenario_paths = (
        [Path(p) for p in args.scenarios]
        if args.scenarios
        else [SCENARIOS_DIR / name for name in DEFAULT_SCENARIO_FILES]
    )
    policies = tuple(args.policies) if args.policies else POLICY_NAMES

    if args.json:
        payload = _build_json_payload(
            scenario_paths, policies, args.update_interval_ms, args.min_slack_ms
        )
        print(json.dumps(payload, indent=2))
    else:
        _print_table(
            scenario_paths,
            policies,
            args.update_interval_ms,
            args.min_slack_ms,
            args.details,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
