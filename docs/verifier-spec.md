# Independent Verifier Specification

This document specifies the independent verification protocol and checks implemented in [`tools/verify/`](../tools/verify/) for validating EVerest charging-site runs (on Linux or QNX 8.0) against depot scenario expectations.

The verifier is intentionally decoupled from energy-management internals: it observes only external/internal MQTT telemetry, EVerest process logs, and an independent scenario expectation file.

---

## 1. Inputs

A verification run takes three inputs:

1. **Scenario expectation manifest (`spec.json`)**:
   - `scenario_name`: human-readable scenario identifier.
   - `nominal_voltage_v` (integer, default `230`): nominal AC phase-to-neutral voltage in V used only when a limit message provides current (`A`) and phase count without `total_power_W`.
   - `power_tolerance_w` (integer, default `0`): allowed measurement margin in W.
   - `transition_grace_ms` (integer, default `0`): optional settling window in ms immediately following a scheduled site-limit reduction for asynchronous 1 Hz telemetry alignment.
   - `site_limits`: contiguous list of `{start, end, limit_w}` windows covering the run (`start`/`end` in RFC3339 UTC, `limit_w` in integer Watts).
   - `chargers`: list of `{evse_id, max_power_w}` defining each charger's rated hardware limit in Watts.
   - `vehicles`: list of expected vehicle sessions `{van_id, evse_id, plug_in, departure, energy_needed_wh, max_power_w, expected_ready}` (`expected_ready` defaults to `true`; in intentionally oversubscribed scenarios such as S1-B or S2-B, an expected-dropped vehicle can set `expected_ready: false` while still verifying its delivered energy / shortfall).
   - `min_ready_count` (integer, optional): minimum number of vehicles that must leave ready (`>= energy_needed_wh` by `departure`). Defaults to count of vehicles with `expected_ready == true`.
   - `require_all_chargers_telemetry` (boolean, default `true`): requires every configured charger to emit powermeter telemetry.
   - `allow_error_logs` (boolean, default `false`): if `false`, any `ERRO` or `CRIT` line in `everest.log` fails log integrity.

2. **MQTT telemetry stream (`mqtt.jsonl`)**:
   Newline-delimited JSON records captured from Mosquitto during the run:
   ```json
   {"ts": "2026-12-15T05:30:00Z", "topic": "everest_api/evse_manager_1/var/powermeter", "payload": {...}}
   ```
   `ts` may be RFC3339 UTC (`"2026-12-15T05:30:00Z"`) or integer epoch milliseconds (`ts_ms`). If `payload.timestamp` is present (as in `Powermeter`), it takes precedence for meter measurement timing. All numeric JSON values are parsed as exact `int` or `fractions.Fraction` (never IEEE-754 `float`).

3. **EVerest log file (`everest.log`, optional)**:
   Captured stdout/stderr or Boost.Log file emitted by EVerest (`lib/everest/log` severity tags `VERB`, `DEBG`, `INFO`, `WARN`, `ERRO`, `CRIT`).

---

## 2. EVerest Topics and Fields Used

The verifier supports EVerest 2026.10.1's legacy `API` module topics, `EVerestAPI` 1.0 topics (`evse_manager_consumer_API` / `powermeter_API`), and internal framework module topics (`everest_modules/...`):

| Signal | Topic patterns (`<evse>` = `evse_id` / module ID) | Fields read | Unit / Type | Purpose |
|---|---|---|---|---|
| **Powermeter** | `everest_api/<evse>/var/powermeter`<br>`everest_api/1/evse_manager_consumer/<evse>/e2m/powermeter`<br>`everest_modules/<evse>/impl/evse/var/powermeter` | `timestamp`<br>`power_W.total`<br>`energy_Wh_import.total`<br>`current_A.{L1,L2,L3}` | RFC3339<br>W<br>Wh<br>A | Instantaneous power per charger and cumulative imported energy for site limit, charger limit, and vehicle energy checks |
| **Session info** | `everest_api/<evse>/var/session_info`<br>`everest_api/1/evse_manager_consumer/<evse>/e2m/session_info` | `state`<br>`charged_energy_wh`<br>`latest_total_w`<br>`datetime`<br>`permanent_fault` | enum<br>Wh<br>W<br>RFC3339<br>bool | Corroborates session state (`Charging`, `Finished`, `Unplugged`), fault flag, and session energy delta |
| **Session events** | `everest_api/1/evse_manager_consumer/<evse>/e2m/session_event`<br>`everest_modules/<evse>/impl/evse/var/session_event` | `event`<br>`transaction_started.meter_value.energy_Wh_import.total`<br>`transaction_finished.meter_value.energy_Wh_import.total` | enum<br>Wh<br>Wh | Exact transaction start/stop energy boundaries (`TransactionStarted`, `TransactionFinished`, `SessionFinished`) |
| **EVSE limits** | `everest_api/<evse>/var/limits`<br>`everest_modules/<evse>/impl/evse/var/limits` | `max_current`<br>`nr_of_phases_available` | A<br>int | Cross-checks active charger current/phase allocation (`A * phases * nominal_voltage_v`) |
| **Enforced limits** | `everest_api/1/evse_manager_consumer/<evse>/e2m/enforced_limits`<br>`everest_modules/<evse>/impl/evse/var/enforced_limits` | `limits_root_side.total_power_W.value`<br>`limits_root_side.ac_max_current_A.value`<br>`limits_root_side.ac_max_phase_count.value`<br>`valid_for` | W<br>A<br>int<br>s | Verifies EnergyManager commands never exceed site/charger limits and detects stale `valid_for` expiries |
| **Hardware caps** | `everest_api/<evse>/var/hardware_capabilities`<br>`everest_api/1/evse_manager_consumer/<evse>/e2m/hw_capabilities` | `max_current_A_import`<br>`max_phase_count_import` | A<br>int | Cross-checks charger hardware rating against `spec.json` |
| **Connector list** | `everest_api/connectors` | JSON array of module IDs | `[str]` | Optional discovery of configured EVSE module IDs |
| **EVerest log** | `everest.log` | Severity (`VERB`..`CRIT`), module/process, message, `Enforce limits <A>A <W>W <ph> ph` | text | Detects `ERRO`/`CRIT` faults and corroborates EnergyManager limit decisions |

---

## 3. Verification Checks

All calculations use exact integer (`int`) and rational (`fractions.Fraction`) arithmetic over Watts (`W`), Watt-hours (`Wh`), and epoch milliseconds (`ms`).

### Check 1: Site Limit Respected (`site_limit`)

- Reconstructs a piecewise-constant (zero-order hold) timeline over all powermeter sample timestamps and `site_limits` segment boundaries `[t_a, t_b)`.
- At each interval `[t_a, t_b)` (skipping `[seg.start_ms, seg.start_ms + transition_grace_ms)` when `transition_grace_ms > 0` and site limit decreased):
  $$\sum_{c \in \text{chargers}} P_c(t_a) \le L_{\text{site}}(t_a) + \text{power\_tolerance\_w}$$
- Also checks `EnforcedLimits` allocations if present: the sum of latest active `enforced_limits` across chargers at any instant must not exceed `L_site(t) + power_tolerance_w`.
- **Fail condition:** any interval where measured site power (or enforced total) exceeds the active limit.

### Check 2: Per-Charger Limits Respected (`charger_limits`)

- For each charger `c` and each powermeter sample at timestamp `t`:
  - Determine the effective upper bound `max_w(c, t)`:
    - If a vehicle `v` in `vehicles` is assigned to `c` with `v.plug_in_ms <= t < v.departure_ms`:
      `max_w(c, t) = min(charger[c].max_power_w, v.max_power_w)`.
    - If no vehicle is plugged into `c` at `t`:
      `max_w(c, t) = 0` (no phantom power outside a vehicle's plug-in window).
  - Assert `0 <= P_c(t) <= max_w(c, t) + power_tolerance_w`.
- Also verifies cumulative `energy_Wh_import.total` is monotonically non-decreasing per charger.
- **Fail condition:** any sample exceeding `max_w(c, t) + power_tolerance_w`, negative power, or decreasing cumulative meter energy.

### Check 3: Energy per Vehicle by Departure (`vehicle_energy`)

- For each vehicle `v` on `evse_id` over window `[plug_in_ms, departure_ms]`:
  - Baseline meter reading `E_start`: `energy_Wh_import.total` from the latest sample at or before `plug_in_ms` (or the `TransactionStarted` meter value / earliest sample in `[plug_in_ms, departure_ms]` if meter starts at `0` on plug-in).
  - Departure meter reading `E_end`: `energy_Wh_import.total` from the latest sample at or before `departure_ms` (never counting energy delivered *after* `departure_ms`!).
  - Delivered energy by departure: `E_delivered = E_end - E_start` (with `session_info.charged_energy_wh` / `TransactionFinished` cross-check when meter readings are absent).
  - Ready check: `ready = (E_delivered >= v.energy_needed_wh)`.
  - Completion time: earliest timestamp `t <= departure_ms` where `E(t) - E_start >= v.energy_needed_wh`; `slack_ms = departure_ms - completion_ms` when `ready` is `true`.
- **Fail conditions:**
  - Any vehicle with `expected_ready == true` is not ready by `departure_ms` (shortfall or late delivery after `departure_ms`).
  - Total ready vehicles `< min_ready_count`.

### Check 4: Telemetry & Log Integrity (`log_integrity`)

- If `require_all_chargers_telemetry` is `true`, every charger in `spec.json` must have at least one powermeter sample.
- If `everest.log` is provided and `allow_error_logs` is `false`, any line with severity `ERRO` or `CRIT` (or `permanent_fault: true` in `session_info`) fails the check.

---

## 4. PASS / FAIL Output Format

### Exit codes
- `0`: Overall verdict is `PASS` (all checks passed).
- `1`: Overall verdict is `FAIL` (one or more checks failed).
- `2`: Invalid CLI arguments or malformed input files.

### Human-readable output
Prints overall verdict (`VERDICT: PASS` or `VERDICT: FAIL`), per-check summary (`PASS`/`FAIL` and counts), per-vehicle table (`van_id`, `evse_id`, `delivered_wh`, `needed_wh`, `shortfall_wh`, `ready`, `completion_time`, `slack_ms`), and all recorded violations with timestamp, check name, observed value, and limit.

### JSON output (`--json`)
```json
{
  "schema_version": "1.0",
  "scenario_name": "S2-A",
  "verdict": "PASS",
  "checks": {
    "site_limit": {"passed": true, "violation_count": 0},
    "charger_limits": {"passed": true, "violation_count": 0},
    "vehicle_energy": {"passed": true, "ready_count": 6, "total_vehicles": 6, "min_ready_count": 6},
    "log_integrity": {"passed": true, "error_count": 0, "missing_chargers": []}
  },
  "vehicles": [
    {
      "van_id": "V4",
      "evse_id": "evse_manager_4",
      "needed_wh": "11000",
      "delivered_wh": "11000",
      "shortfall_wh": "0",
      "ready": true,
      "completion_ts": "2026-12-15T06:54:19Z",
      "slack_ms": "341000"
    }
  ],
  "violations": [],
  "metadata": {}
}
```

---

## 5. Negative Fixtures That Must Fail

Every implementation of the verifier must fail (`exit 1`, `verdict == "FAIL"`) on the following negative test fixtures in `tools/verify/fixtures/`:

| Fixture | Failure injected | Expected failing check |
|---|---|---|
| `neg_site_limit` | Sum of charger powers is `26,000 W` during a `22,000 W` site limit window | `site_limit` |
| `neg_charger_limit` | Rate-limited vehicle/charger (`V4`, `7,400 W` max) draws `11,000 W` | `charger_limits` |
| `neg_energy_shortfall` | Vehicle `E2` receives only `9,500 Wh` of `11,000 Wh` by `06:30` departure | `vehicle_energy` |
| `neg_late_delivery` | Vehicle `E1` reaches `11,000 Wh` at `06:35` (5 min *after* `06:30` departure, only `10,083 Wh` at `06:30`) | `vehicle_energy` |
| `neg_critical_log` | `everest.log` contains a `CRIT` fault (and `session_info` reports `permanent_fault: true`) | `log_integrity` |

A matching positive baseline fixture (`pos_s2a`) must pass (`exit 0`, `verdict == "PASS"`).
