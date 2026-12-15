# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Unit tests for individual verifier checks and edge cases."""

from __future__ import annotations

import unittest

from tools.verify.checks import verify_run
from tools.verify.models import (
    ChargerSpec,
    SiteLimitWindow,
    VehicleExpectation,
    VerifierSpec,
    parse_rfc3339_ms,
)
from tools.verify.parsers import parse_mqtt_jsonl


class CheckEdgeCaseTests(unittest.TestCase):
    def test_enforced_limits_sum_exceeding_site_limit_fails(self) -> None:
        t0 = parse_rfc3339_ms("2026-12-15T05:30:00Z")
        t1 = parse_rfc3339_ms("2026-12-15T06:30:00Z")
        spec = VerifierSpec(
            scenario_name="enforced_exceeded",
            site_limits=(SiteLimitWindow(t0, t1, 22_000),),
            chargers=(
                ChargerSpec("evse_1", 11_000),
                ChargerSpec("evse_2", 11_000),
            ),
            vehicles=(
                VehicleExpectation("V1", "evse_1", t0, t1, 11_000, 11_000),
                VehicleExpectation("V2", "evse_2", t0, t1, 11_000, 11_000),
            ),
        )
        # Powermeter stays within 22 kW, but enforced_limits commands 16A * 3 * 230V = 11040 W each (22080 W).
        tel = parse_mqtt_jsonl(
            [
                '{"ts": "2026-12-15T05:30:00Z", "topic": "everest_api/evse_1/var/powermeter", "payload": {"timestamp": "2026-12-15T05:30:00Z", "power_W": {"total": 11000}, "energy_Wh_import": {"total": 0}}}',
                '{"ts": "2026-12-15T05:30:00Z", "topic": "everest_api/evse_2/var/powermeter", "payload": {"timestamp": "2026-12-15T05:30:00Z", "power_W": {"total": 11000}, "energy_Wh_import": {"total": 0}}}',
                '{"ts": "2026-12-15T06:30:00Z", "topic": "everest_api/evse_1/var/powermeter", "payload": {"timestamp": "2026-12-15T06:30:00Z", "power_W": {"total": 0}, "energy_Wh_import": {"total": 11000}}}',
                '{"ts": "2026-12-15T06:30:00Z", "topic": "everest_api/evse_2/var/powermeter", "payload": {"timestamp": "2026-12-15T06:30:00Z", "power_W": {"total": 0}, "energy_Wh_import": {"total": 11000}}}',
                '{"ts": "2026-12-15T05:30:00Z", "topic": "everest_api/1/evse_manager_consumer/evse_1/e2m/enforced_limits", "payload": {"valid_for": 60, "limits_root_side": {"ac_max_current_A": {"value": 16, "source": "EM"}, "ac_max_phase_count": {"value": 3, "source": "EM"}}}}',
                '{"ts": "2026-12-15T05:30:00Z", "topic": "everest_api/1/evse_manager_consumer/evse_2/e2m/enforced_limits", "payload": {"valid_for": 60, "limits_root_side": {"ac_max_current_A": {"value": 16, "source": "EM"}, "ac_max_phase_count": {"value": 3, "source": "EM"}}}}',
            ]
        )
        report = verify_run(spec, tel)
        self.assertFalse(report.passed)
        self.assertFalse(report.site_limit_passed)

    def test_missing_charger_telemetry_fails_log_integrity(self) -> None:
        t0 = parse_rfc3339_ms("2026-12-15T05:30:00Z")
        t1 = parse_rfc3339_ms("2026-12-15T06:30:00Z")
        spec = VerifierSpec(
            scenario_name="missing_telemetry",
            site_limits=(SiteLimitWindow(t0, t1, 22_000),),
            chargers=(
                ChargerSpec("evse_1", 11_000),
                ChargerSpec("evse_2", 11_000),
            ),
            vehicles=(VehicleExpectation("V1", "evse_1", t0, t1, 11_000, 11_000),),
        )
        tel = parse_mqtt_jsonl(
            [
                '{"ts": "2026-12-15T05:30:00Z", "topic": "everest_api/evse_1/var/powermeter", "payload": {"timestamp": "2026-12-15T05:30:00Z", "power_W": {"total": 11000}, "energy_Wh_import": {"total": 0}}}',
                '{"ts": "2026-12-15T06:30:00Z", "topic": "everest_api/evse_1/var/powermeter", "payload": {"timestamp": "2026-12-15T06:30:00Z", "power_W": {"total": 0}, "energy_Wh_import": {"total": 11000}}}',
            ]
        )
        report = verify_run(spec, tel)
        self.assertFalse(report.passed)
        self.assertFalse(report.log_integrity_passed)
        self.assertEqual(report.missing_chargers, ("evse_2",))


if __name__ == "__main__":
    unittest.main()
