# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Independent exact-arithmetic reference simulator for depot EV charging."""

from .models import (
    MS_PER_HOUR,
    MS_PER_MINUTE,
    MS_PER_SECOND,
    LimitSegment,
    RunResult,
    Scenario,
    SlackCheckResult,
    VanOutcome,
    VanSpec,
    format_time_ms,
    load_scenario,
    parse_time_ms,
)
from .policies import POLICY_NAMES, run_policy
from .sim import (
    DEFAULT_MIN_SLACK_MS,
    DEFAULT_SURGE_NUMERATOR,
    DEFAULT_SURGE_DENOMINATOR,
    check_slack,
    run_all_policies,
    run_sensitivity_plus_3pct,
    scale_scenario_energy,
)

__all__ = [
    "DEFAULT_MIN_SLACK_MS",
    "DEFAULT_SURGE_DENOMINATOR",
    "DEFAULT_SURGE_NUMERATOR",
    "LimitSegment",
    "MS_PER_HOUR",
    "MS_PER_MINUTE",
    "MS_PER_SECOND",
    "POLICY_NAMES",
    "RunResult",
    "Scenario",
    "SlackCheckResult",
    "VanOutcome",
    "VanSpec",
    "check_slack",
    "format_time_ms",
    "load_scenario",
    "parse_time_ms",
    "run_all_policies",
    "run_policy",
    "run_sensitivity_plus_3pct",
    "scale_scenario_energy",
]
