# DepotReady in EVerest's energy manager

Design for plugging the `depotready` planner into EVerest 2026.10.1 (`6ec45dd`). This note decides the integration point. It does not add the module.

The planner is the standalone C++17 library in `depotready/`. `plan` takes integer watts, watt-hours and milliseconds, and returns a power setpoint per plugged-in vehicle plus a shortfall for anyone who cannot leave with the energy they need. A gap below 1 Wh is not a shortfall. EVerest's energy types use floats; the conversion happens once, in the module, at the boundary.

## Integration point

A new EVerest module, `DepotReady`, sits beside `EnergyManager`. It is the same shape as `AcTemperatureDerating`: it calls `set_external_limits` on `EnergyNode`s. `EnergyManager` keeps its fast-charging broker and turns those tighter caps into the limits each EVSE must follow.

`EnergyManager` cannot host the planner itself. `types/energy.yaml` has no departure time and no watt-hour target. `EnergyManagerImpl::run_optimizer` always builds a `BrokerFastCharging` (`EnergyManagerImpl.cpp`, the comment marked FIXME) and that broker only sees the `EnergyFlowRequest` tree. Departure time and remaining energy are published on `evse_manager.ev_info`.

### Files and functions the module uses

| Step | Where | What |
|---|---|---|
| Read the session | `interfaces/evse_manager.yaml` vars `session_event`, `ev_info`, `powermeter` | Plug-in, departure, remaining energy, meter |
| Pair a charger with its node | `lib/everest/external_energy_limits` `get_evse_sink_by_evse_id` | Connection `mapping.evse` equals `EvseManager` `connector_id` |
| Write a cap | `external_energy_limits` command `set_external_limits` | One `types::energy::ExternalLimits` per node |
| Store it | `EnergyNode::external_energy_limitsImpl::handle_set_external_limits` | Emits `EnergyNode::signalExternalLimit` |
| Apply it to the schedule | `energyImpl::set_external_limits` | Calls `process_schedule_with_limits`, which clamps current to `fuse_limit_A` |
| Distribute | `EnergyManager::init` subscribes to `energy_flow_request`; `EnergyManagerImpl::start` calls `run_optimizer` every `update_interval` | `BrokerFastCharging::tradeImpl` buys up to `total_power_W` and `ac_max_current_A` |
| Push down | The callback in `EnergyManager::init` | `r_energy_trunk->call_enforce_limits` with `valid_for = update_interval * 10` |

`set_external_limits` replaces the node's whole external schedule. In this demo, `DepotReady` is the only module connected to those `external_limits` implementations. A second writer on the same node (OCPP, temperature derating) would replace the plan.

### Energy tree

```
EnergyManager
  energy_trunk → site EnergyNode          fuse = hardware ceiling (at least 44 kW)
    energy_consumer → charger EnergyNode  one per EVSE, fuse = that charger's hardware max
      energy_consumer → EvseManager.energy_grid

DepotReady
  site_limits    → site EnergyNode.external_limits
  charger_limits → each charger EnergyNode.external_limits
  evse           → each EvseManager.evse
```

`EvseManager` `connector_id` is the integer in the OCPP three-tier model. Every `DepotReady` connection to that EVSE and to its charger node sets `mapping.evse` to that same integer. `EvseManager` `evse_id` is the eMI3 string (`DE*PNX*E1234567*1`) and is not the mapping key.

The site fuse stays the hardware ceiling. The operational limit, including a scheduled dip, is the external schedule the module writes. `process_schedule_with_limits` will clamp a current above `fuse_limit_A`, so a schedule watt value above `fuse_limit_A * nominal_voltage_V * phase_count` is silently reduced and the planner would over-promise. The schedule must stay within the fuse.

## Config keys

New keys on `DepotReady`:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `update_interval` | integer seconds | `1` | Same unit as `EnergyManager.update_interval`. How often `plan` runs and caps are written. |
| `nominal_ac_voltage` | number | `230` | Volt, phase to neutral. Must match `EnergyManager.nominal_ac_voltage` and each node's `nominal_voltage_V`. Used only to turn a watt setpoint into amperes. |
| `phase_count` | integer | `3` | Used when a charger node has not yet published `capabilities`. |
| `site_limit_schedule_json` | string | `[]` | Array of `{"from": "<RFC3339>", "site_w": <integer watts>}`. Piecewise constant. The last step holds forever. An empty array is 0 W, matching the library's rule that the limit is 0 before the first step. |
| `route_plan_json` | string | `[]` | Array of `{"connector_id": <int>, "arrive": "<RFC3339>", "depart": "<RFC3339>", "need_wh": <int>, "max_w": <int>, "pinned": <bool>}`. The fleet forecast. The demo's vans live here. |
| `default_dwell_s` | integer | `0` | Used only when neither the vehicle nor the route plan gives a departure. `0` means no invented deadline. |

Requirements:

| Requirement | Interface | Connections | Mapping |
|---|---|---|---|
| `evse` | `evse_manager` | 1..128 | `evse: <connector_id>` |
| `charger_limits` | `external_energy_limits` | 1..128 | same `connector_id` as the EVSE it caps |
| `site_limits` | `external_energy_limits` | 1 | the site node |

The module provides interface `depotready` with three variables, published every update: `setpoint_w` (array of `{connector_id, power_w}`, because the type system has no integer-keyed map), `all_feasible` (boolean), and `at_risk` (array of `{connector_id, departure_time, shortfall_wh}`).

Existing keys the demo must set on `EnergyManager`, because the broker buys in slices and will not exceed a cap but will stop on a slice boundary:

| Key | Demo value | Why |
|---|---|---|
| `update_interval` | `1` | Same tick as `DepotReady`. |
| `slice_watt` | `100` | 7400 W and 11000 W are multiples of 100. The default 500 W slice would stop short of a 7400 W cap. |
| `slice_ampere` | `0.1` | Fine enough that the derived current cap is what binds. |
| `nominal_ac_voltage` | `230` | Matches the nodes. |
| `switch_3ph1ph_while_charging_mode` | `Never` | A watt cap is not turned into a phase change. |

On each charger `EnergyNode` and on the site node: `enhance_external_schedule: true`, `nominal_voltage_V: 230`, `phase_count` and `fuse_limit_A` at the hardware rating.

## Where departure time and energy come from

For each `connector_id` in the route plan, and for any EVSE that starts a session, the module fills one `depotready::Vehicle`.

**Present.** From `SessionStarted` until `SessionFinished` the vehicle is plugged in. `arrive_ms` is the `SessionStarted` timestamp once that event has been seen. Before that, a route-plan entry still goes into `plan` with its forecast `arrive`, so later slots are reserved for a van that has not plugged in yet. An unplanned session uses `SessionStarted` as its arrival.

**Departure.** Three sources, in this order:

1. `ev_info.departure_time`, an RFC3339 UTC string, when it parses and is strictly after now. ISO 15118-2 publishes it from `EvseV2G` `iso_server.cpp` only when `DepartureTime_isUsed` is set, as `now + DepartureTime` seconds. A value of 0 becomes "now", which fails the "strictly after now" check, so it does not override the route plan. (The SA-schedule path in that file treats 0 as one day; the published `departure_time` does not.) ISO 15118-20 publishes the same shape of timestamp from `Evse15118D20` `ISO15118_chargerImpl.cpp` (`seconds_from_now_to_rfc3339`). `IsoMux` forwards either one. `EvseManager` stores it from `subscribe_departure_time` onto `ev_info` and publishes `ev_info`.
2. Else the route plan `depart` for this `connector_id`.
3. Else, if `default_dwell_s > 0`, `SessionStarted` plus that many seconds. The simulated car's `EvManager.departure_time` (seconds after session start, default 86400) is not read. The demo puts departures in the route plan.

When no source yields a departure after now, the vehicle is left out of `plan`. It is not reported at risk. After `plan` returns, the module gives it leftover power at this instant only: `site_w` now, minus the sum of setpoints, split in `connector_id` order, each piece capped at that vehicle's `max_w`.

**Energy.** Two sources:

1. `ev_info.remaining_energy_needed`, documented as watt-hours. On AC, `EvseManager` sets it from `subscribe_ac_eamount` (ISO 15118 `EAmount`, published by `EvseV2G` as `ac_eamount`). On DC it sets it from `subscribe_dc_ev_energy_request`. When this field is present and non-negative, `need_wh` is that value rounded up to the next integer watt-hour and `delivered_wh` is 0, because the field is already the remainder. `EvManager.e_amount` is a simulator config in kWh; the module does not read it and trusts `ev_info`.
2. Else the route plan `need_wh`, with `delivered_wh` equal to the floored increase in `powermeter.energy_Wh_import.total` since `SessionStarted`. `EvseManager` publishes that `powermeter` var. The library's 1 Wh tolerance absorbs the floor.

When neither source has a need, the vehicle is omitted from `plan` and treated like a vehicle with no departure: leftover only, not at risk. The module logs that once per session. It does not invent an 11 kWh need.

**Maximum power.** The minimum of the values that are present and positive: `ev_info.maximum_power_limit` (watts), the charger node's `capabilities.total_power_W` (published from `external_energy_limitsImpl::ready`), and the route plan `max_w`. If none of those exist, `max_w` is 0 and the setpoint stays 0.

**Pinned.** Only the route plan sets `pinned`. ISO 15118 has no such flag.

The vehicle id string passed to the library is the decimal `connector_id`.

## How a per-charger limit is applied each update

1. A thread wakes every `update_interval` seconds.
2. It builds `depotready::Input`: `now_ms`, the site schedule as `LimitStep`s (RFC3339 converted to unix milliseconds), and one `Vehicle` per planned or plugged-in charger that has both a departure and a need.
3. It calls `depotready::plan`.
4. It assigns leftover watts, as above, to vehicles that were omitted.
5. It writes the site schedule once, from `ready`, to `site_limits` as `schedule_import`: one `ScheduleReqEntry` per step, `limits_to_root.total_power_W` and `limits_to_leaves.total_power_W` set to `site_w`, source `"DepotReady"`, plus the matching `ac_max_current_A` of `site_w / (nominal_ac_voltage * phase_count)`. `schedule_export` is a single 0 W / 0 A entry. The last step holds forever, which matches both the library and `ExternalLimits`.
6. Every tick, for every charger, it calls `charger_limits[connector_id].call_set_external_limits` with a single import entry timestamped now:
   - `total_power_W` on both `limits_to_root` and `limits_to_leaves` = the integer setpoint, as a float, source `"DepotReady"`
   - `ac_max_current_A` on both sides = `setpoint / (nominal_ac_voltage * phase_count)`
   - `ac_max_phase_count` = the node's phase count
   - export schedule all zeros
   - `schedule_setpoints` empty

   A vehicle that is not plugged in, or whose setpoint is 0, gets an explicit 0 W and 0 A entry. The last external entry would otherwise stay in force after the car leaves.

7. `handle_set_external_limits` forwards the object on `signalExternalLimit`. `energyImpl::set_external_limits` stores it as the node's `schedule_import` and runs `process_schedule_with_limits`. Current already at or below the fuse is kept; current above the fuse becomes `fuse_limit_A`. The node publishes `energy_flow_request`.
8. `EnergyManagerImpl::on_energy_flow_request` stores that tree. On the next `update_interval` (sooner if the request is a priority request), `run_optimizer` runs `BrokerFastCharging::tradeImpl`, which buys import up to the offered `total_power_W` and `ac_max_current_A` and no further. The sum of charger caps is at most the site schedule, and the site node caps the parent offer as well.
9. `EnergyManager::init` sends each result with `call_enforce_limits`. `EvseManager` publishes the result on `enforced_limits`. Those enforced limits are valid for `update_interval * 10` seconds. The external cap itself stays until the next `set_external_limits`.

The setpoint therefore takes effect on the following energy-manager pass, one `update_interval` after it is written. `BrokerFastCharging` still aims to charge as fast as the cap allows, so within a tick the charger is held to the setpoint the planner just computed.

## Test plan

This note was checked by reading the 2026.10.1 tree. The mapping unit test compiles with the module. The six-EVSE config has not been executed.

**Library, already specified for `depotready/`.** Scenario S2, minute by minute, each van needing 11 kWh. V1 04:00–07:30 at 11 kW, V2 04:45–07:45 at 11 kW, V3 04:45–08:00 at 11 kW, V4 04:45–07:00 at 7.4 kW, E1 and E2 05:20–06:30 at 11 kW. Site limit 44 kW, falling at 05:30 and returning to 44 kW at 06:30.

| Dip | `plan` ready |
|---|---|
| 22 kW | 6/6 |
| 11 kW | 5/6. `plan` leaves E2 short 10,400 Wh. `tools/refsim` reports 9,083 Wh. The module publishes 10,400 Wh. |

**Mapping.** `everest-core_plan_mapping_tests` feeds that S2 route plan and a frozen clock into the function that builds `Input` and the function that builds `ExternalLimits`:

- During the 22 kW dip, the sum of `total_power_W` is at most 22000, each charger is at most its `max_w`, and V4 is at most 7400.
- At the 11 kW dip the same bounds hold with 11000. `plan` keeps V2, V3, V4 and E1, packs them into the earliest slots, and leaves E2 the residual: 3600 W from 05:20 to 05:30 and 0 W during the dip. That is 600 Wh delivered, so `at_risk` is E2 short 10,400 Wh. The module publishes that figure. `tools/refsim` reports 9,083 Wh because its joint schedule defers vehicles that can wait and gives E2 the early power they would have taken. Both figures already include leftover power. They are not a before-and-after pair.
- A `departure_time` equal to now does not replace the route-plan departure.
- A session with no departure and no route entry produces no `at_risk` row. Its cap is whatever leftover the module assigned, and it is 0 when the planned setpoints already use the whole site limit.
- A charger whose session has finished is written as 0 W and 0 A.

**Linux site run.** `config/config-depotready-s2.yaml` is six `EvseManager`s on the tree above, `slice_watt` 100, the S2 route plan, and the 11 kW dip. It has not been executed. Pass means the `depotready` variables match the table above and no enforced limit exceeds the active site schedule.

**needs-qnx-run.** The same six-EVSE config on QNX 8.0. Nothing in this note was run on QNX.
