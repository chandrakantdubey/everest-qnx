# everest-qnx

Bring [EVerest](https://github.com/EVerest/EVerest), the Linux Foundation Energy open-source software stack for EV charging stations, to **QNX 8.0**. Add **DepotReady**, departure-aware energy management for fleet depots.

> **Status (December 15, 2026):** work in progress. Everything listed under "Works today" was run on QNX 8.0.0 (x86_64, QEMU/KVM), with evidence in `docs/PORTING.md` and the linked pull requests. Not ready for production use.

## See it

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

| What | On Linux | On QNX 8.0 |
|---|---|---|
| DepotReady planner library (`depotready/`) | 14/14 tests pass | **14/14 tests pass, built natively** |
| EVerest's code generator `ev-cli` (needs Rust `rpds-py`) | yes | **yes** (`scripts/qnx-python-deps.sh`, using QNX's `target-lexicon` fork) |
| EVerest `base;core` CMake configure | yes | **yes**, completes |
| EVerest io library (`lib/everest/io`) | yes | **builds and links**: `socket.cpp` ported (23 errors → 0); CAN, netlink and TUN left out on QNX |
| EVerest `everest_io` + `framework` libraries | yes | **build and link** (patches 0013–0025); a program linked against `libframework.so` with no undefined symbols loads and runs |
| Simulated charging session (`config/qnx-sil-ac-basic.yaml`) | — | next |

## Where is QNX

| QNX-specific part | File |
|---|---|
| Running the QNX 8.0 target under QEMU/KVM with user-mode networking | `scripts/run-qsti.sh` |
| QNX 8.0 epoll, eventfd, timerfd and signalfd (package `qnx-fd-notify`): what compiles, what doesn't | `tools/probe-linux-apis.sh`, `docs/porting-inventory.md` |
| Patches making EVerest's io library and framework build and link on QNX: `EPOLLRDHUP`, BSD socket options, `SO_BINDTODEVICE` fallback, MAC address through `getifaddrs`/`AF_LINK`, linking `libepoll`/`libeventfd`/`libtimerfd`, C linkage for `timerfd.h` | `patches/everest/0001`–`0025`, `docs/PORTING.md` |
| Building EVerest's Python tooling on QNX (Rust, maturin, `target-lexicon` fork) | `scripts/qnx-python-deps.sh`, `docs/qnx-python-deps.md` |
| An 8-module simulated charging site with no ISO 15118, sized for QNX | `config/qnx-sil-ac-basic.yaml` |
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
