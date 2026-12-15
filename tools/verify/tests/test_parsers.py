# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Unit tests for MQTT JSONL and EVerest log parsers."""

from __future__ import annotations

import unittest
from fractions import Fraction

from tools.verify.models import parse_rfc3339_ms
from tools.verify.parsers import parse_everest_log, parse_mqtt_jsonl


class ParserTests(unittest.TestCase):
    def test_parses_all_three_everest_topic_families_with_exact_fractions(self) -> None:
        lines = [
            '{"ts": "2026-12-15T05:30:00Z", "topic": "everest_api/connectors", "payload": ["evse_manager_1", "evse_manager_2"]}',
            '{"ts": "2026-12-15T05:30:00Z", "topic": "everest_api/evse_manager_1/var/powermeter", "payload": {"timestamp": "2026-12-15T05:30:00Z", "power_W": {"total": 7333.333}, "energy_Wh_import": {"total": 100.5}}}',
            '{"ts": "2026-12-15T05:30:01Z", "topic": "everest_api/1/evse_manager_consumer/evse_manager_2/e2m/enforced_limits", "payload": {"uuid": "evse_manager_2", "valid_for": 10, "limits_root_side": {"ac_max_current_A": {"value": 16, "source": "EM"}, "ac_max_phase_count": {"value": 3, "source": "EM"}}}}',
            '{"ts": "2026-12-15T05:30:02Z", "topic": "everest_modules/evse_manager_3/impl/evse/var/session_event", "payload": {"event": "TransactionStarted", "transaction_started": {"meter_value": {"energy_Wh_import": {"total": 500}}}}}',
        ]
        tel = parse_mqtt_jsonl(lines, nominal_voltage_v=230)
        self.assertEqual(tel.connectors, ("evse_manager_1", "evse_manager_2"))
        self.assertEqual(tel.powermeter["evse_manager_1"][0].power_w, Fraction("7333.333"))
        self.assertEqual(tel.powermeter["evse_manager_1"][0].energy_wh_import, Fraction("100.5"))
        self.assertEqual(tel.enforced_limits["evse_manager_2"][0].power_w, Fraction(16 * 3 * 230))
        self.assertEqual(tel.session_events["evse_manager_3"][0].event, "TransactionStarted")
        self.assertEqual(tel.session_events["evse_manager_3"][0].meter_import_wh, Fraction(500))

    def test_parses_everest_log_with_ansi_colors(self) -> None:
        lines = [
            "2026-12-15 05:30:00.123456 \x1b[1;92m[INFO]\x1b[0m energy_manager  evse_manager_1 Enforce limits 16A 11040W 3 ph",
            "2026-12-15 05:31:00.000000 [CRIT] evse_manager_2  Fault detected",
        ]
        entries = parse_everest_log(lines)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].severity, "INFO")
        self.assertEqual(entries[0].module, "energy_manager")
        self.assertEqual(entries[0].ts_ms, parse_rfc3339_ms("2026-12-15T05:30:00.123Z"))
        self.assertEqual(entries[1].severity, "CRIT")


if __name__ == "__main__":
    unittest.main()
