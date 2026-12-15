# everest-qnx

Bring [EVerest](https://github.com/EVerest/EVerest), the Linux Foundation Energy open-source software stack for EV charging stations, to **QNX 8.0**. Add **DepotReady**, departure-aware energy management for fleet depots.

> **Status (December 15, 2026):** work in progress. Everything listed under "Works today" was run on QNX 8.0.0 (x86_64, QEMU/KVM), with evidence in `docs/PORTING.md` and the linked pull requests. Not ready for production use.

## See it

- **Demo video (2:49):** https://youtu.be/S7zTNn9mS7A, with every QNX result shown in it recorded live on QNX 8.0
- **Project page:** https://devpost.com/software/everest-qnx-everest-ev-charging-stack-on-qnx-8-0

Open the static dispatcher view (`console/index.html`) to replay scenario **S2-A** during the `05:30–06:30` grid drop (`44 -> 22 kW`), or follow the 5-minute Linux walkthrough in [docs/demo.md](docs/demo.md):

![DepotReady Dispatcher View at 06:10 during S2-A](console/screenshots/s2a-depotready-0610.png)

## The problem DepotReady solves

When a depot's power is limited, EVerest's energy manager shares power between chargers without knowing when each vehicle has to leave. DepotReady charges vehicles in the order they must depart, checks whether every departure can still be met, and reports which vehicle will be short and by how much.

Six vans, each needing 11 kWh. The site limit drops from 44 kW to 22 kW for an hour, and van V4 can only draw 7.4 kW (scenario S2-A):

| Policy | Vans ready at departure |
|---|---:|
| First come, first served | 4 / 6 |
| EVerest's current even split | 4 / 6 |
| Earliest departure first | 5 / 6 |
| **DepotReady** | **6 / 6** |

The result holds with at least 5 minutes of slack per van, and still with every energy need raised by 3%. Three implementations, written separately, agree on these counts: the C++ library (`depotready/`), the exact-arithmetic Python reference simulator (`tools/refsim/`) and an earlier planning model. Run it yourself:
```bash
python3 -m tools.refsim                                   # all scenarios and policies
cmake -S depotready -B build/dr -G Ninja && cmake --build build/dr && ctest --test-dir build/dr
```

## Works today

All of this was run on QNX 8.0.0 (x86_64, QEMU/KVM), EVerest 2026.10.1 with the 34 patches in `patches/everest/`. Evidence, with the exact commands and output, is in `evidence/`.

| What | On QNX 8.0 | Evidence |
|---|---|---|
| EVerest io library, framework, manager and 8 modules | **build natively** | `docs/PORTING.md` |
| A simulated IEC 61851 AC charging session (`config/qnx-sil-ac-basic.yaml`, 8 modules) | **runs**: Session Started, Charging, Transaction Finished (0.088 kWh), Session Finished; clean exit | `evidence/g2-sil-session/after-fixes/` |
| Module start-up | crash found and fixed (patch 0031): 61/70 clean starts before, 45/45 after | `evidence/g2-sil-session/after-fixes/` |
| Modules stop when the manager dies, QNX-native (patch 0034, pulses) | after `kill -9` of the manager: 0 modules left within ~50 ms in 10/10 runs (without it, 2 of 2 keep running) | `evidence/qnx-parent-death/` |
| EVerest's io unit tests | 213 run, 180 pass, 1 skipped; the failures are catalogued by cause | `evidence/io-tests-qnx/` |
| DepotReady planner library (`depotready/`) | 14/14 tests pass, built natively | `depotready/` |
| DepotReady EVerest module (patch 0033) | links; mapping tests 8/8 | `evidence/depotready-module-qnx/` |
| DepotReady live, 3 chargers, site limit 18 → 6 kW (`config/qnx-sil-depotready.yaml`) | urgent van 200/200 Wh, van 1 301/300 Wh, van 2 236/250 Wh (**open:** two module behaviours, described in the evidence) | `evidence/depotready-qnx3-live/` |
| EVerest's code generator `ev-cli` (Rust `rpds-py`) | runs | `scripts/qnx-python-deps.sh` |

On Linux (GitHub Actions, Ubuntu 24.04, every pull request): the full patch series applies, the patched io library builds with warnings on, and the refsim, verifier, console-data and DepotReady tests pass.

## Where is QNX

| QNX-specific part | File |
|---|---|
| Running the QNX 8.0 target under QEMU/KVM with user-mode networking | `scripts/run-qsti.sh` |
| QNX 8.0 epoll, eventfd, timerfd and signalfd (package `qnx-fd-notify`): what compiles, what doesn't | `tools/probe-linux-apis.sh`, `docs/porting-inventory.md` |
| Patches for QNX: BSD socket options, `EPOLLRDHUP`, `SO_BINDTODEVICE` fallback, MAC address through `getifaddrs`/`AF_LINK`, `libepoll`/`libeventfd`/`libtimerfd`/`libsignalfd`, C linkage for `timerfd.h` and `signalfd.h` | `patches/everest/`, `docs/PORTING.md` |
| QNX 8.0 epoll cannot be nested: a watcher thread signals an eventfd instead (patch 0030) | `docs/PORTING.md` |
| QNX's C library does not reset its allocator after `fork()`: the manager prepares each module's exec before forking (patch 0031) | `docs/PORTING.md` |
| `PR_SET_PDEATHSIG` replaced with QNX message passing: `_NTO_CHF_COID_DISCONNECT` and `_PULSE_CODE_COIDDEATH` (patch 0034) | `docs/PORTING.md`, `evidence/qnx-parent-death/` |
| Building EVerest's Python tooling on QNX (Rust, maturin, `target-lexicon` fork) | `scripts/qnx-python-deps.sh`, `docs/qnx-python-deps.md` |
| Simulated charging sites sized for QNX (no ISO 15118) | `config/qnx-sil-ac-basic.yaml`, `config/qnx-sil-depotready.yaml` |
| Tutorial: port a Linux epoll event loop to QNX 8.0 | `codelab/port-epoll-event-loop-to-qnx.md` |

## How this repository works

- **No EVerest source here.** `scripts/fetch-everest.sh` fetches the pinned release (2026.10.1), and `scripts/apply-patches.sh` applies `patches/everest/`, one logical change per patch, each ready for upstream review.
- **No QNX SDP files or images.** You need your own QNX SDP 8.0, free for non-commercial use through [QNX Everywhere](https://www.qnx.com/getqnx).
- **Build instructions:** `docs/BUILD.md` and the build section of `AGENTS.md`.

| Path | Contents |
|---|---|
| `scripts/` | Fetch EVerest, apply patches, run the QNX target, build QNX Python dependencies |
| `patches/everest/` | Our changes to EVerest |
| `depotready/` | Departure-aware charging planner (C++17, no EVerest dependency) |
| `tools/refsim/` | Independent reference simulator (Python, exact arithmetic) |
| `tools/verify/` | Independent verifier for recorded EVerest runs |
| `config/` | EVerest configurations for the simulated site |
| `docs/` | Porting notes, design, build instructions |

## Upstream projects

- EVerest: <https://github.com/EVerest/EVerest> (Apache-2.0)
- QNX open-source ports: <https://github.com/qnx-ports>

## License

Apache-2.0, see [LICENSE](LICENSE). Third-party notices are in [NOTICE](NOTICE).
