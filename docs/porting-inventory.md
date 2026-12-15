# Porting inventory: Linux-specific code in EVerest 2026.10.1

What EVerest uses that QNX 8.0 doesn't provide as-is, and what to do about it. File and line references are for tag `2026.10.1`.

**How "QNX status" was measured.** Each API was compiled with `g++ -std=c++17 -fsyntax-only` on QNX 8.0 (kernel 2026/06/05, 8.0.5 package set) after installing `qnx-fd-notify-dev` in the guest. The probe script is `tools/probe-linux-apis.sh`. **OK** means it compiles. It doesn't mean the behavior matches Linux; each fix still needs a test on the target.

## 1. Summary

| Area | Needed for the simulated site? | QNX status |
|---|---|---|
| epoll, eventfd, timerfd, signalfd | Yes (event loop) | Present, with one missing flag (`EPOLLRDHUP`) |
| `prctl` (process name, parent-death signal, capabilities) | Yes (framework, process launch) | Missing |
| `pipe2` with `O_DIRECT` | Yes (framework) | `pipe2` present, `O_DIRECT` missing |
| `CLOCK_BOOTTIME`, `CLOCK_MONOTONIC_COARSE` | Yes (helpers) | Missing |
| CAN, netlink, TUN/TAP, `AF_PACKET`, `SIOCGIFHWADDR` | No (hardware and ISO 15118 side) | Missing; exclude |
| systemd / sdbus (`lib/everest/system`) | No (optional dependency) | Not applicable; exclude |
| Energy manager, EnergyNode, Auth, API, simulators | Yes | No Linux-specific calls found |

## 2. Event loop: `lib/everest/io`

EVerest's `FdEventHandler` is level-triggered `epoll`. It never uses `EPOLLET`, `EPOLLONESHOT` or `epoll_pwait`, which are the pieces QNX's epoll lacks.

| Use | Where | QNX status | Proposed change |
|---|---|---|---|
| `epoll_create1`, `epoll_ctl`, `epoll_wait`, `EPOLL_CLOEXEC` | `lib/everest/io/src/event/fd_event_handler.cpp` | OK | None |
| `EPOLLIN`, `EPOLLOUT`, `EPOLLERR`, `EPOLLHUP`, `EPOLLPRI` | `fd_event_handler.cpp:28,46` | OK | None |
| **`EPOLLRDHUP`** | `fd_event_handler.cpp:36,58` | **Missing** | Guard with `#ifdef EPOLLRDHUP`. Where a peer closes, QNX reports `EPOLLHUP` or a read of 0 bytes. Check the behavior of each socket type with a test on the target. |
| `eventfd`, `eventfd_read`, `eventfd_write`, `EFD_NONBLOCK`, `EFD_CLOEXEC`, `EFD_SEMAPHORE` | `io/src/event/event_fd.cpp` | OK | None |
| `timerfd_create`, `timerfd_settime`, `TFD_NONBLOCK` | `io/src/event/timer_fd.cpp` | OK | None |
| `signalfd` | `framework/src/system_unix.cpp:220` | OK (header and function) | Test on the target. |

## 3. Sockets and networking: `lib/everest/io`

| Use | Where | QNX status | Proposed change |
|---|---|---|---|
| `SOCK_NONBLOCK`, `SOCK_CLOEXEC`, `MSG_NOSIGNAL`, `accept4` | `io/src/socket/socket.cpp:536`, `tcp/tcp_socket.cpp:92`, `tls/tls_listener.cpp:80,94` | OK | None |
| `AF_PACKET`, `<linux/if_packet.h>`, `SIOCGIFHWADDR` | `io/src/socket/socket.cpp:15,594,615,1255`; `modules/EVSE/EvseManager/CpStateFrameEmitter.cpp:12,108,117,152` | Missing | Exclude the raw-packet code on QNX. `CpStateFrameEmitter` is an optional feature; confirm how it is enabled. |
| `/dev/net/tun`, `<linux/if_tun.h>` | `io/src/socket/socket.cpp:801`; `io/src/tun_tap/tap_handler.cpp` | Missing | Exclude TUN/TAP on QNX |
| netlink (`AF_NETLINK` routing sockets) | `io/src/netlink/*` | Header missing (`AF_NETLINK` itself compiles) | Exclude |
| SocketCAN (`<linux/can.h>`, `AF_CAN`) | `io/src/can/*` | Missing | Exclude for now. QNX has an experimental SocketCAN (`github.com/qnx/socketcan`), not needed for the simulated site. |

## 4. Process control: `lib/everest/framework`, `run_application`

| Use | Where | QNX status | Proposed change |
|---|---|---|---|
| `prctl(PR_SET_NAME)` | `framework/lib/runtime.cpp:751`; `framework/everestjs/everestjs.cpp:682` | `<sys/prctl.h>` missing | Use `pthread_setname_np` (present) |
| **`prctl(PR_SET_PDEATHSIG)`** | `framework/src/system_unix.cpp:175`; `run_application/src/run_application.cpp:148` (already `#ifdef __linux__`) | Missing | Needs a design decision. The manager relies on it so modules die with their parent. Candidate: a watchdog thread in each module that exits when its parent disappears (read of a pipe the parent holds), or `procmgr_event_notify_add` on the QNX side. Prototype and test on the target. |
| `prctl(PR_CAP_AMBIENT)`, `capget`, `capset`, `<linux/capability.h>`, `<sys/syscall.h>` | `framework/lib/capabilities.cpp:10-49` | Missing | Exclude on QNX. QNX uses process abilities (`procmgr_ability`) for the same purpose; mapping them is part of the QNX-native work. |
| `pipe2` with `O_DIRECT` | `framework/src/system_unix.cpp:137,142` | `pipe2` OK, `O_DIRECT` missing | The code already falls back to `pipe2` without `O_DIRECT`; guard the first call |
| `<sys/prctl.h>` include | `framework/include/framework/runtime.hpp:15` | Missing | Guard the include |
| `signalfd` | see §2 | OK | — |

## 5. Time: `lib/everest/helpers`

| Use | Where | QNX status | Proposed change |
|---|---|---|---|
| `CLOCK_BOOTTIME`, `CLOCK_MONOTONIC_COARSE`, `<sys/syscall.h>` | `helpers/src/clockshift.cpp:40,75` | Missing | Treat as `CLOCK_MONOTONIC` on QNX, or disable the clock-shift helper. It is used for tests that fast-forward time; check whether the demo needs it. |

## 6. Optional parts to exclude from the first build

| Part | Reason |
|---|---|
| `lib/everest/system` (113 Linux-specific lines) | Built only when `sdbus-cpp` is enabled. Not needed. |
| `EVEREST_PACKAGES` `iso15118`, `ocpp` | Start with `base;core;runtime`. Add OCPP later if time allows. |
| SLAC modules (`EvseSlac`, `EvSlac`, `McsDataLink`) | Raw Ethernet frames |
| Hardware drivers (`modules/HardwareDrivers`) | Need real hardware |
| EEBUS (`modules/EnergyManagement/EEBUS`) | Needs gRPC |
| Backtrace (`modules/EVSE/EvseManager/backtrace.hpp`) | Already guarded with `__linux__` |

## 7. Dependencies on QNX

Available in the QNX package repository (8.0.5): `boost-dev`, `openssl-dev`, `sqlite-dev`, `libpcap-dev`, `libevent-dev`, `libwebsockets-dev`, `curl-dev`, `nlohmann-json`, `fmt-dev`, `pugixml-dev`, `python3-dev`, `python3-yaml`, `python3-jinja2`, `nodejs`, `doxygen`.

Not available: `mosquitto` (build from `github.com/qnx-ports/mosquitto`), `libcap-dev` (not needed if capabilities are excluded), `yaml-cpp`, Howard Hinnant's `date`, `cppcheck`. Some of these EVerest fetches itself through CPM; confirm each in the first configure run.

## 8. Not yet checked

- Every module's own use of the APIs above beyond the files listed (the search covered the framework, io, run_application, tls, helpers, EvseManager, EnergyManager, EnergyNode, Auth, API, the simulators, Store and System).
- Runtime behavior, as opposed to compile-time availability, of every "OK" row.
