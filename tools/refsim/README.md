# Independent Reference Simulator (`tools/refsim`)

An independent, Python 3 standard-library-only reference simulator for depot EV charging scenarios using exact integer/rational arithmetic (`W`, `Wh`, `ms`, and `W*ms` via `fractions.Fraction`).

## Policies

- **`fcfs`**: First come, first served (earliest plug-in time).
- **`edf`**: Earliest departure first.
- **`even_split`**: Capped even-split (water-filling) across active chargers, matching the continuous limit of EVerest `EnergyManager` (`BrokerFastCharging` round-robin slice trading; discrete 500 W slice mode is also available as `even_split_500w`).
- **`depot_ready`**: Online departure-aware scheduler using exact integer max-flow / min-cost max-flow over contiguous time slots:
  - knows only currently plugged-in vehicles and the site-limit schedule;
  - checks exact feasibility by max-flow;
  - when feasible, delivers energy as early as possible (least-laxity tie-breaking within the active step);
  - when infeasible, maximizes the number of ready vehicles (breaking ties by earliest departure) and allocates leftover energy in departure order.
- **`oracle`**: Offline optimal baseline using the same exact solver with advance knowledge of all future vehicle arrivals.

## Scenarios (`tools/refsim/scenarios/`)

Each van needs `11 kWh` (`11,000 Wh`) and chargers deliver up to `11 kW` (`11,000 W`), except `V4` in S2 which is onboard-limited to `7.4 kW` (`7,400 W`). Site limit starts at `44 kW`, drops to `X` at `05:30`, and returns to `44 kW` at `06:30`.

- **`s1a.json` (S1-A, `X = 22 kW`)** / **`s1b.json` (S1-B, `X = 11 kW`)**: `V1`–`V4` plug in at `04:45` and depart `07:30`, `07:45`, `08:00`, `08:30`; `E1` and `E2` plug in `05:30` and depart `06:30`.
- **`s2a.json` (S2-A, `X = 22 kW`)** / **`s2b.json` (S2-B, `X = 11 kW`)**: `V1` plugs in `04:00` (dep `07:30`), `V2` `04:45` (`07:45`), `V3` `04:45` (`08:00`), `V4` `04:45` (`07:00`, `7.4 kW` cap), `E1` & `E2` `05:20` (`06:30`).

## Results Summary

| Scenario | FCFS | EDF | EVerest even-split | DepotReady (online) | Oracle (offline) | DepotReady slack >= 5 min | DepotReady +3% energy |
|---|---:|---:|---:|---:|---:|---|---|
| **S1-A** (`X = 22 kW`) | 4/6 | 6/6 | 4/6 | 6/6 | 6/6 | Fail (`E1`, `E2`: 0.0 min) | Fail (4/6) |
| **S1-B** (`X = 11 kW`) | 4/6 | 5/6 | 4/6 | 5/6 (`E2` short 11.000 kWh) | 5/6 (`E2` short 11.000 kWh) | Fail (`E1`: 0.0 min) | Fail (4/6) |
| **S2-A** (`X = 22 kW`) | 4/6 | 5/6 (`V4` short 0.517 kWh) | 4/6 | **6/6** | **6/6** | **Pass (min 5.0 min)** | **Pass (6/6)** |
| **S2-B** (`X = 11 kW`) | 4/6 | 4/6 | 4/6 | 5/6 (`E2` short 9.083 kWh) | 5/6 (`E2` short 9.083 kWh) | Fail (`E1`, `V4`: 0.0 min) | Fail (4/6) |

### Key Verification Notes

1. **S2-A is the robust headline scenario**: DepotReady achieves **6/6** (vs **5/6** for EDF, **4/6** for FCFS, and **4/6** for EVerest even-split), keeps at least **5.0 minutes** of slack on every van (`E1`: 5.0 min, `E2`: 5.0 min, `V4`: 5.7 min), and holds **6/6** when all energy needs are raised by **+3%** (`11.330 kWh`).
2. **S1-A and S1-B margin limits**: `E1` and `E2` have only a 60-minute window (`05:30`–`06:30`) for `11.000 kWh` at `11.000 kW`, leaving **0.0 min** of slack and making `+3%` (`11.330 kWh`) physically impossible for `E1`/`E2`.
3. **S2-B margin limits and `E2` shortfall**: In `[05:30, 06:30]` (`11.000 kWh` available), `E1` needs `9.167 kWh` and `V4` needs `1.750 kWh` (`10.917 kWh` combined), leaving only `0.083 kWh` (`~27 s` at `11 kW`) of margin. Thus `S2-B` cannot meet a 5-minute slack bar or a `+3%` energy surge (`4/6`). Giving leftover power in departure order shifts `V2`/`V3` after `06:30` so `E2` receives `1.833 kWh` in `05:20`–`05:30` plus the `0.083 kWh` spare (`1.917 kWh` total, shortfall `9.083 kWh <= 10.400 kWh`).

## Usage

```bash
# Run all scenarios across all 5 policies
python3 -m tools.refsim

# Detailed per-van output
python3 -m tools.refsim --details

# Machine-readable JSON output
python3 -m tools.refsim --json

# Include exact per-interval timeline in JSON output
python3 -m tools.refsim --scenario tools/refsim/scenarios/s2a.json --timeline

# Run unit and scenario tests
python3 -m unittest discover -s tools/refsim/tests -v
```
