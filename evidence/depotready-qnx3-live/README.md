# DepotReady live on QNX 8.0: three chargers (config/qnx-sil-depotready.yaml)

Target: QNX 8.0.0 x86_64 (QEMU, 3 GB), EVerest 2026.10.1 with patches 0001-0034 (guest commit `0209bed`),
20 module instances. The config's `2026-01-01T00:00:00Z` timestamps were shifted to the launch time
(`T0 = 2026-12-15T15:12:52Z`) instead of setting the guest clock: moving the clock back stalls MQTT (a first
attempt lost the broker connection 11 s after the clock was set). `manager.log` is this run.

| Connector | Need (ready-by) | Delivered at unplug | |
|---|---|---|---|
| 3 (E1) | 200 Wh by 00:05:45 | 200 Wh | met |
| 1 | 300 Wh by 00:07:30 | 301 Wh | met |
| 2 | 250 Wh by 00:07:30 | 236 Wh | **short 14 Wh** |

All 20 modules ran for the whole scenario; the manager exited with status 0; no core files. Refsim on the
same scenario: even split 2/3 (E1 short 108 Wh), DepotReady 3/3.

An earlier run with the original route plan (departures at the unplug times, connector 2 needing 300 Wh)
gave E1 197 Wh of 200, connector 1 302 of 300, connector 2 280 of 300.

## Why connector 2 falls short (from the log)
1. **A pause costs seconds.** When DepotReady sets a charger to 0 W, EvseManager turns PWM off; resuming
   turns it on again (`Set PWM On (10.4%)` at 15:18:44, off at 15:18:47, on again at 15:18:53). The
   planner assumes power changes take effect at once.
2. **Charging stops at the ready-by time.** At 15:20:23, connector 2's ready-by time, PWM goes off and
   stays off although the car is still plugged in and short: after the planned departure the module gives
   the charger 0 W instead of leftover power.

Both are module behaviour, not QNX. Open questions for the module: keep charging an unfinished vehicle
after its planned departure, and avoid 0 W caps (or account for their restart time).
