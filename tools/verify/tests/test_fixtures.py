# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Fixture tests verifying positive PASS and negative FAIL scenarios + CLI exit codes."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.verify.checks import verify_run
from tools.verify.cli import main as cli_main
from tools.verify.parsers import load_verifier_spec, parse_everest_log, parse_mqtt_jsonl

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


class FixtureTests(unittest.TestCase):
    def _run_fixture(self, name: str):
        d = FIXTURES_DIR / name
        spec = load_verifier_spec(d / "spec.json")
        tel = parse_mqtt_jsonl(d / "mqtt.jsonl", nominal_voltage_v=spec.nominal_voltage_v)
        logs = parse_everest_log(d / "everest.log")
        return verify_run(spec, tel, logs)

    def test_positive_s2a_fixture_passes(self) -> None:
        report = self._run_fixture("pos_s2a")
        self.assertTrue(report.passed)
        self.assertEqual(report.verdict, "PASS")
        self.assertEqual(report.ready_count, 6)
        self.assertEqual(report.violations, ())

    def test_negative_site_limit_fails_site_limit_only(self) -> None:
        report = self._run_fixture("neg_site_limit")
        self.assertFalse(report.passed)
        self.assertFalse(report.site_limit_passed)
        self.assertTrue(report.charger_limits_passed)
        self.assertTrue(report.vehicle_energy_passed)
        self.assertTrue(report.log_integrity_passed)

    def test_negative_charger_limit_fails_charger_limits_only(self) -> None:
        report = self._run_fixture("neg_charger_limit")
        self.assertFalse(report.passed)
        self.assertTrue(report.site_limit_passed)
        self.assertFalse(report.charger_limits_passed)
        self.assertTrue(report.vehicle_energy_passed)
        self.assertTrue(report.log_integrity_passed)

    def test_negative_energy_shortfall_fails_vehicle_energy_only(self) -> None:
        report = self._run_fixture("neg_energy_shortfall")
        self.assertFalse(report.passed)
        self.assertTrue(report.site_limit_passed)
        self.assertTrue(report.charger_limits_passed)
        self.assertFalse(report.vehicle_energy_passed)
        self.assertTrue(report.log_integrity_passed)

    def test_negative_late_delivery_fails_vehicle_energy_only(self) -> None:
        report = self._run_fixture("neg_late_delivery")
        self.assertFalse(report.passed)
        self.assertTrue(report.site_limit_passed)
        self.assertTrue(report.charger_limits_passed)
        self.assertFalse(report.vehicle_energy_passed)
        self.assertTrue(report.log_integrity_passed)

    def test_negative_critical_log_fails_log_integrity_only(self) -> None:
        report = self._run_fixture("neg_critical_log")
        self.assertFalse(report.passed)
        self.assertTrue(report.site_limit_passed)
        self.assertTrue(report.charger_limits_passed)
        self.assertTrue(report.vehicle_energy_passed)
        self.assertFalse(report.log_integrity_passed)

    def test_cli_exit_codes_and_json_output(self) -> None:
        buf = io.StringIO()
        pos_dir = FIXTURES_DIR / "pos_s2a"
        with redirect_stdout(buf):
            rc = cli_main(
                [
                    "--spec",
                    str(pos_dir / "spec.json"),
                    "--mqtt",
                    str(pos_dir / "mqtt.jsonl"),
                    "--log",
                    str(pos_dir / "everest.log"),
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["verdict"], "PASS")
        self.assertEqual(parsed["checks"]["vehicle_energy"]["ready_count"], 6)

        neg_dir = FIXTURES_DIR / "neg_site_limit"
        with redirect_stdout(io.StringIO()):
            rc_neg = cli_main(
                [
                    "--spec",
                    str(neg_dir / "spec.json"),
                    "--mqtt",
                    str(neg_dir / "mqtt.jsonl"),
                    "--log",
                    str(neg_dir / "everest.log"),
                ]
            )
        self.assertEqual(rc_neg, 1)


if __name__ == "__main__":
    unittest.main()
