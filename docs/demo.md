# 5-Minute Walkthrough (Linux Host)

Run the DepotReady scenarios, replay the `06:10` power-drop crunch in the dispatcher view, and verify telemetry fixtures on any Linux machine using only Python 3 (standard library only — no QNX SDP or EVerest build required).

---

## 1. Run `tools/refsim` on S2-A and S2-B

In scenarios **S2-A** and **S2-B**, six vans each need `11.000 kWh`. The site limit starts at `44 kW`, drops for one hour during `05:30–06:30` (`22 kW` in S2-A, `11 kW` in S2-B), and returns to `44 kW` at `06:30`. Express vans `E1` and `E2` plug in at `05:20` and leave at `06:30`; `V4` is onboard-limited to `7.4 kW` and leaves at `07:00`.

Run the exact-arithmetic reference simulator on both scenarios:

```bash
python3 -m tools.refsim \
  --scenario tools/refsim/scenarios/s2a.json \
  --scenario tools/refsim/scenarios/s2b.json
```

Observed output:

```text
Scenario | fcfs                                          | edf                                          | even_split                                   | depot_ready              | oracle                   | DepotReady slack>=5m   | DepotReady +3%
---------+-----------------------------------------------+----------------------------------------------+----------------------------------------------+--------------------------+--------------------------+------------------------+---------------
S2-A     | 4/6 (E1 short 0.917 kWh; E2 short 7.600 kWh)  | 5/6 (V4 short 0.517 kWh)                     | 4/6 (E1 short 4.181 kWh; E2 short 4.181 kWh) | 6/6                      | 6/6                      | PASS (min 5.0m)        | PASS (6/6)
S2-B     | 4/6 (E1 short 7.367 kWh; E2 short 10.400 kWh) | 4/6 (V4 short 1.750 kWh; E2 short 7.333 kWh) | 4/6 (E1 short 7.275 kWh; E2 short 7.275 kWh) | 5/6 (E2 short 9.083 kWh) | 5/6 (E2 short 9.083 kWh) | FAIL (V4,E1; min 0.0m) | FAIL (4/6)
```

How to read the table:

- **S2-A (`X = 22 kW`)**: `fcfs` and EVerest's `even_split` both finish `4/6` (starving `E1` and `E2`). `edf` gets `E1` and `E2` out on time, then starves rate-limited `V4` (`5/6`, `V4 short 0.517 kWh`). **DepotReady** schedules `V4` inside the drop window alongside `E1` and `E2`, reaching **`6/6`** (`PASS` on both `>= 5.0m` slack and `+3%` energy surge).
- **S2-B (`X = 11 kW`)**: only `11 kWh` is available during `05:30–06:30`, so no policy can charge all six vans. **DepotReady** maximizes vans ready (`5/6`, matching the offline `oracle`) and reports the exact shortfall (`E2 short 9.083 kWh`), whereas `fcfs`, `edf`, and `even_split` drop to `4/6`.

Run the simulator test suite:

```bash
python3 -m unittest discover -s tools/refsim/tests -v
```

Observed result:

```text
Ran 12 tests in 4.022s

OK
```

---

## 2. Open the Dispatcher View (`console/`) at the `06:10` Crunch

Open `console/index.html` directly from the filesystem (`file://`):

```bash
xdg-open "console/index.html?scenario=S2-A&policy=depot_ready&t=06:10"
```

Or serve it over HTTP and open `http://127.0.0.1:8080/?scenario=S2-A&policy=depot_ready&t=06:10`:

```bash
python3 -m http.server 8080 --directory console
```

What to look for during the **S2-A `06:10` crunch** (click **06:10 Crunch** or scrub to `06:10:00`):

1. **DepotReady (`6/6`)**: During the shaded `05:30–06:30` `22.0 kW` drop, DepotReady holds `V2` and `V3` in `WAITING` (they depart at `07:45`/`08:00`) and allocates `7.4 kW` to `V4`, `3.6 kW` to `E1`, and `11.0 kW` to `E2` — keeping **0 at risk** (`min slack 5.0m`).

   ![S2-A DepotReady at 06:10](../console/screenshots/s2a-depotready-0610.png)

2. **Switch to EDF (`5/6`)**: Click **EDF** in the policy bar (or scrub to `06:20`). `E1` and `E2` consume all `22.0 kW` until `06:20`, pushing `V4` past its point of no return (`AT RISK`, `short 0.517 kWh`).
3. **Switch to EVerest even-split (`4/6`)** or **FCFS (`4/6`)**: Neither policy reads departure times, leaving `E1` and `E2` short at `06:30` (`-4.181 kWh` each under `even_split`).
4. **Switch to S2-B (`44 -> 11 kW`)**: Click **S2-B** at the top to see DepotReady protect `5/6` vans while flagging `E2` (`short 9.083 kWh`).

---

## 3. Run the Independent Verifier (`tools/verify`)

`tools/verify` checks recorded EVerest MQTT telemetry and logs against [`docs/verifier-spec.md`](verifier-spec.md) for four properties: `site_limit`, `charger_limits`, `vehicle_energy` by departure, and `log_integrity`.

Run it on the positive S2-A fixture:

```bash
python3 -m tools.verify \
  --spec tools/verify/fixtures/pos_s2a/spec.json \
  --mqtt tools/verify/fixtures/pos_s2a/mqtt.jsonl \
  --log tools/verify/fixtures/pos_s2a/everest.log
```

Observed output (exit code `0`):

```text
Scenario: S2-A (positive fixture)
VERDICT: PASS
  site_limit:     PASS (0 violations)
  charger_limits: PASS (0 violations)
  vehicle_energy: PASS (6/6 ready, min 6)
  log_integrity:  PASS (errors=0, missing=0)

Vehicles:
  V1   (evse_manager_1): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T05:00:00Z slack=9000000 ms
  V2   (evse_manager_2): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T06:40:00Z slack=3900000 ms
  V3   (evse_manager_3): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T06:51:00Z slack=4140000 ms
  V4   (evse_manager_4): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T06:55:00Z slack=300000 ms
  E1   (evse_manager_5): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T06:25:00Z slack=300000 ms
  E2   (evse_manager_6): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T06:25:00Z slack=300000 ms
```

Now run it on a negative fixture (`neg_site_limit`, where chargers draw `26,000 W` during a `22,000 W` site limit):

```bash
python3 -m tools.verify \
  --spec tools/verify/fixtures/neg_site_limit/spec.json \
  --mqtt tools/verify/fixtures/neg_site_limit/mqtt.jsonl \
  --log tools/verify/fixtures/neg_site_limit/everest.log
```

Observed output (exit code `1`):

```text
Scenario: neg_site_limit
VERDICT: FAIL
  site_limit:     FAIL (1 violations)
  charger_limits: PASS (0 violations)
  vehicle_energy: PASS (3/3 ready, min 3)
  log_integrity:  PASS (errors=0, missing=0)

Vehicles:
  V1   (evse_manager_1): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T06:00:00Z slack=3600000 ms
  V2   (evse_manager_2): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T06:00:00Z slack=3600000 ms
  V3   (evse_manager_3): ready=True  delivered=11000/11000 Wh short=0 Wh done=2026-12-15T06:40:00Z slack=1200000 ms

Violations:
  [site_limit] 2026-12-15T05:00:00Z: Site power 26000 W exceeds limit 22000 W at 2026-12-15T05:00:00Z
```

Run the verifier unit and negative-fixture test suite:

```bash
python3 -m unittest discover -s tools/verify/tests -v
```

Observed result:

```text
Ran 11 tests in 0.043s

OK
```
