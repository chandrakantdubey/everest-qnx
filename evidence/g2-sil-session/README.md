# Simulated AC charging session on QNX 8.0

One IEC 61851 AC session (no ISO 15118, no SLAC) with `config/qnx-sil-ac-basic.yaml`, run by the EVerest
manager on QNX 8.0.0 x86_64 under QEMU (`uname.txt`). EVerest 2026.10.1 with patches 0001-0030 of this
repository (`everest-commits-run2.txt`). Built and run natively on the guest.

## Result

`manager.log`, first run:

```
11:20:55.494528 connector_1: Ready to start charging
11:20:57.111218 connector_1: EVSE IEC Session Started: EVConnected
11:20:57.567627 connector_1: EVSE IEC Transaction Started (0 kWh)
11:20:59.237791 connector_1: EVSE IEC Charger state: PrepareCharging->Charging
11:20:59.477434 connector_1: EVSE IEC Event PowerOn
11:21:29.189394 ev_manager:  UNPLUGGED (after "draw_power_regulated 16,3;sleep 30")
11:21:29.831305 connector_1: EVSE IEC Event PowerOff
11:21:29.936240 connector_1: EVSE IEC Transaction Finished: EVDisconnected (0.088 kWh)
11:21:29.941383 connector_1: EVSE IEC Session Finished
```

`session-logs/` is EvseManager's own session log (`session_logging: true`).

For this first run, `fd_event_handler.cpp` was copied to the guest before it was committed. The committed
patch 0030 has the same source; its test was added afterwards. `everest-commits.txt` is the guest's
history at that time.

## Known problems

- **Start-up crash, about 2 in 7 starts.** Shortly after start, one module dies (`auth` with SIGSEGV in
  `manager-run2.log`, `token_validator` in `startup-repeat/try2.clean.log`), and the manager shuts
  everything down. The other starts reached `Charging` (`startup-repeat/try{1,3,4,5}`). The cause is not
  known yet: no core file was written for these crashes, so there is no backtrace.
- **manager segfaults at exit** after `EVerest manager is exiting` on SIGINT (`Memory fault` on the
  console, `manager.core`). The modules are ended with SIGTERM (`signal=15`) instead of shutting down by
  themselves.

## Commands (on the guest)

Build. `build-g2/configure.sh` passes `-DEVEREST_PACKAGES="base;iso15118;ocpp;core;runtime"`, the 8 modules
in `-DEVEREST_INCLUDE_MODULES`, `-Deverest-core_PYTHON_VENV_PATH=/data/home/qnxuser/venv-sys` and six
`-DEVEREST_DEPENDENCY_ENABLED_*=OFF` flags. Then:

```
ninja -k 0 -j 3 Auth DummyTokenProvider DummyTokenValidator EnergyManager EnergyNode EvManager \
  EvseManager YetiSimulator manager
cmake --install .
```

`cmake --install .` installs everything configured, including libwebsockets, iso15118, ocpp, ieee2030,
slac, gpio and can_dpm1000, which were not built. Their `include()` lines in `cmake_install.cmake` and
`lib/everest/cmake_install.cmake` were commented out, and the missing mosquitto and fmt targets
were built with `ninja`.

Broker. EVerest's CPM build of mosquitto 2.0.22 has `WITH_BROKER OFF`, so the broker was built separately
from the same source:

```
cmake -S ~/.cache/CPM/mosquitto/<hash>/mosquitto -B mosq2 -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DWITH_BROKER=ON -DWITH_APPS=OFF -DWITH_PLUGINS=OFF -DWITH_TESTS=OFF -DDOCUMENTATION=OFF \
  -DWITH_CLIENTS=OFF -DWITH_CJSON=OFF -DWITH_STATIC_LIBRARIES=OFF
ninja -C mosq2 mosquitto     # the final link was repeated with -lsocket -lepoll added
mosq2/src/mosquitto -c mosq.conf   # listener 1883 127.0.0.1, listener 1883 ::1, allow_anonymous true
```

With both listeners, the modules connected over `::1` (`mosquitto-trimmed.log`). Whether the IPv4-only
listener was the problem in the first attempts was not isolated.

Run:

```
cd build-g2/dist
./bin/manager --prefix $PWD --config qnx-sil-ac-basic.yaml
```
