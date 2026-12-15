# SIL session after patches 0030 (amended) and 0031

Target: QNX 8.0.0 x86_64 (QEMU, 4 vCPU, 3 GB), native build of EVerest 2026.10.1 with patches 0001-0031
(guest commit `86de96b`). Config: `config/qnx-sil-ac-basic.yaml`. All binaries (manager, the 8 modules and
their libraries) come from one build directory.

`manager.log` is run `a1`:
```
EVSE IEC Session Started: EVConnected
EVSE IEC Transaction Started (0 kWh)
EVSE IEC Charger state: PrepareCharging->Charging
EVSE IEC Transaction Finished: EVDisconnected
EVSE IEC Session Finished
```

| Check | Before the fixes | After |
|---|---|---|
| Manager + 2 modules, start repeated | 61/70 clean starts | 45/45 |
| Full SIL session (8 modules) | 5 of 7 starts reached Charging | 7/7 sessions finished |
| Manager exit on SIGINT | segfault (2 of 3 runs) | 4/4 exit status 0, no core file |

How the starts were counted: start mosquitto on a free port, start the manager with two
`DummyTokenValidator` modules, wait for "All modules are initialized", count the module processes, stop
everything. A failed start is a module that died before that point; the core files showed the forked child,
before `exec()`, aborting in `malloc` (fixed by 0031). The exit segfault was in QNX epoll's own thread,
`_epoll_interest_fd_ionotify_handler`, while `~EventHandlerMap` closed descriptors still in the epoll set
(fixed in 0030).
