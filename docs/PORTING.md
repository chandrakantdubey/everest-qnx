# Porting EVerest to QNX 8.0: changes and results

This file records every change we make to EVerest for QNX, and why. The patches themselves are in `patches/everest/`, applied in the order listed in `patches/everest/series`. The background survey of Linux-specific code is `docs/porting-inventory.md`.

**Target:** QNX 8.0 x86_64 (kernel 2026/06/05, 8.0.5 packages) under QEMU/KVM, compiling natively on the guest with the system `g++` (QNX clang 22). Install `qnx-fd-notify-dev` on the guest for the `epoll`, `eventfd`, `timerfd` and `signalfd` headers.

## `lib/everest/io`: compile status

Each source file in `lib/everest/io/src` was compiled on its own on QNX:
```
g++ -std=c++17 -O1 -fPIC -Wall -Wextra -c -D_QNX_SOURCE \
  -I lib/everest/io/include -I lib/everest/util/include -I lib/everest/log/include \
  [-I lib/everest/tls -I lib/everest/tls/include] <file>
```

| Result | Files |
|---|---|
| Compile unchanged (30) | `event/` (except `fd_event_handler`), `tcp/`, `udp/`, `tls/` (7), `raw/raw_socket`, `serial/event_pty`, `serial/pty_handler`, `mdns/mdns_socket`, `netlink/link_tracker`, `netlink/peer_liveness`, `can/can_recv_filter`, `mqtt/mqtt_client`, `utilities/*`, `socket/io_error_record` |
| Fixed by our patches (3) | `event/fd_event_handler`, `mdns/mdns`, `serial/serial` |
| Still failing (8) | `mqtt/mosquitto_cpp` (needs mosquitto, not packaged on QNX), and 7 Linux-only features: `can/can_payload`, `can/socket_can_handler`, `netlink/device_watcher`, `netlink/neighbor_table`, `netlink/route_parser`, `netlink/vcan_netlink_manager`, `tun_tap/tap_handler` |

The event loop works on QNX: `event_fd`, `timer_fd`, `fd_event_client`, `fd_event_sync_interface` and, with patch 0001, `fd_event_handler` all compile. Runtime tests are the next step (`needs-qnx-run`).

## Patches

| # | File | Change | Why | Upstream? |
|---|---|---|---|---|
| 0001 | `io/src/event/fd_event_handler.cpp` | `#define EPOLLRDHUP 0` when it isn't defined | QNX's epoll has no `EPOLLRDHUP`. With 0, `read_hungup` is never requested or reported; a peer that closes is seen as `EPOLLHUP` or a zero-length read. | Yes |
| 0002 | `io/src/mdns/mdns.cpp` | `#include <sys/socket.h>` | `AF_INET`/`AF_INET6` were only declared because glibc's `<arpa/inet.h>` includes it indirectly. Portability bug on any non-glibc system. | Yes |
| 0003 | `io/src/serial/serial.cpp` | `set_extproc_flag()` returns `false` when `EXTPROC` is undefined | `EXTPROC` is a Linux/BSD termios extension. Returning `false` matches the documented contract ("false otherwise"). The PTY then reports that packet/extproc mode is unavailable, instead of the file failing to build. | Yes |
| 0004 | `io/src/socket/socket.cpp` | Include `asm-generic/socket.h`, `linux/if_packet.h`, `linux/if_tun.h` only on Linux | These headers do not exist on QNX. | Yes |
| 0005 | `io/src/socket/socket.cpp` | `apply_so_bindtodevice()` returns `false` where `SO_BINDTODEVICE` is undefined; mDNS sockets skip the option | QNX 8.0 has no `SO_BINDTODEVICE` and no equivalent. `false` is the existing "not permitted" result, so callers use the source-address bind fallback. The mDNS sockets rely on the multicast group join and `IP_MULTICAST_IF`, so on QNX they also receive mDNS from other interfaces. | Yes |
| 0006 | `io/src/socket/socket.cpp` | `apply_unicast_if()` returns `false` where `IP_UNICAST_IF` or `IPV6_UNICAST_IF` is undefined | QNX 8.0 has neither. `IP_MULTICAST_IF` only steers multicast, which `set_multicast_if()` already does, so it is no substitute. IPv4 sockets bind the interface address; **IPv6 sockets given a device name fail with the `bind()` error**, since the file has no IPv6 source-address fallback. | Yes |
| 0007 | `io/src/socket/socket.cpp` | `open_raw_promiscuous_socket()` throws `std::runtime_error` off Linux | `AF_PACKET` and `PACKET_IGNORE_OUTGOING` are Linux only. QNX would use BPF through `io-sock` (out of scope). | Yes |
| 0008 | `io/src/socket/socket.cpp` | `set_tcp_user_timeout()` throws off Linux where `TCP_USER_TIMEOUT` is undefined | QNX has no equivalent (`TCP_KEEPIDLE`, `TCP_KEEPINTVL`, `TCP_KEEPCNT` exist). `tcp_socket::set_user_timeout()` already catches and returns `false`. | Yes |
| 0009 | `io/src/socket/socket.cpp` | `set_netmask()` writes the mask to `ifr_addr` | QNX has no `ifr_netmask`; `SIOCSIFNETMASK` reads `ifr_addr`. On Linux both names are the same union member. | Yes |
| 0010 | `io/src/socket/socket.cpp` | `create_tap_device()` throws off Linux | `/dev/net/tun`, `IFF_TAP`, `TUNSETIFF` are Linux only. QNX has `net/if_tap.h`, a different interface, not ported here. | Yes |
| 0011 | `io/src/socket/socket.cpp` | `get_mac_address()` reads the `AF_LINK` entry of `getifaddrs()` off Linux | QNX has no `SIOCGIFHWADDR` or `ifr_hwaddr`. The descriptor argument is unused there. | Yes |
| 0012 | `io/test/socket_test.cpp` | Tests for an unknown interface and the off-Linux errors | Covers 0007, 0008, 0010, 0011. | Yes |
| 0013 | `framework/include/framework/runtime.hpp`, `lib/runtime.cpp` | Drop `sys/prctl.h` from the header; `runtime.cpp` includes it on Linux and calls `pthread_setname_np(pthread_self(), ...)` elsewhere | The header used nothing from it. `prctl(PR_SET_NAME)` has no QNX equivalent; `pthread_setname_np` is declared in the guest's `pthread.h`. | Yes |
| 0014 | `framework/lib/capabilities.cpp` | Linux capability code only on Linux; elsewhere non-root gets the error "Linux capabilities are not supported on this platform" | `linux/capability.h`, `SYS_capget` and `PR_CAP_AMBIENT` do not exist. QNX has abilities (`procmgr_ability` in `sys/procmgr.h`), a different model, not mapped. `ModuleLoader` only logs the error as a warning. Test added. | Yes |
| 0015 | `framework/src/system_unix.cpp` | `pipe2()` without `O_DIRECT` where it is undefined | QNX has no `O_DIRECT`. The exec handshake is one short write read by one `read()`; packet mode is not needed. | Yes |
| 0016 | `framework/src/system_unix.cpp` | No `PR_SET_PDEATHSIG` off Linux; one warning is logged in the manager | QNX has no equivalent. Design: the manager already calls it a backstop; its shutdown paths and `ModuleProcessGuard` stop modules. **A module outlives a manager that is killed or crashes.** Not silent: `SubProcess::create()` logs once. Patch 0034 closes the gap on QNX; the warning stays as the fallback where no channel can be created. | Yes |
| 0017 | `framework/lib/serial.cpp` | `#include <sstream>`, `<iomanip>` | Used but only reached through libstdc++ internals. | Yes |
| 0018 | `framework/lib/serial.cpp` | `B230400` case only if defined; `CRTSCTS` replaced by `IHFLOW \| OHFLOW` | QNX `termios.h` stops at `B115200`, so 230400 baud is reported as unsupported. QNX names the hardware flow control bits `IHFLOW`/`OHFLOW` (Boost.Asio uses them the same way). | Yes |
| 0019 | `tls/src/tls.cpp` | `SA_RESTART` only where defined | QNX `signal.h` has it commented out ("not supported yet"). The handler only has to interrupt `poll()`, which returns `EINTR` either way. Not run on QNX. | Yes |
| 0020 | `tls/src/tls.cpp` | `IPV6_JOIN_GROUP` instead of `IPV6_ADD_MEMBERSHIP` | Same value and `ipv6_mreq` on glibc (alias); QNX only has the former. | Yes |
| 0021 | `tls/src/tls.cpp` | `sockaddr_in6` filled by field name, `sin6_len` set on QNX | QNX's struct starts with `sin6_len`, so the positional initializer put `AF_INET6` into the length (the narrowing error). | Yes |
| 0022 | `date/src/date.cpp` | Range check in nanoseconds; result cast to the duration of `utc_time_point` | `utc_time_point::duration` is `system_clock::duration`: nanoseconds with libstdc++, **microseconds with libc++ (QNX)**. On QNX the range is wider and fractions are truncated to microseconds. Linux unchanged. The existing `date_tests` have not been run on QNX. | Yes |
| 0023 | `io/src/CMakeLists.txt` | Leave CAN, netlink (including `link_tracker`, `peer_liveness`) and TUN/TAP sources out when `CMAKE_SYSTEM_NAME` is `QNX` | They include `linux/can.h`, `linux/netlink.h` etc. `link_tracker` and `peer_liveness` compile but need symbols of the excluded files, so an executable fails to link with `--no-allow-shlib-undefined`. The io tests that use them still need excluding (issue: io unit tests on QNX). | Yes |
| 0024 | `io/src/event/timer_fd.cpp` | `extern "C"` around `<sys/timerfd.h>` on QNX | That header has no C++ guard (`epoll.h`, `eventfd.h` do), so the mangled `timerfd_create(int, int)` was referenced. | Yes |
| 0025 | `io/src/CMakeLists.txt` | Link `epoll`, `eventfd`, `timerfd` on QNX | These live in separate libraries on QNX, not in libc. | Yes |
| 0026 | `modules/EVSE/EvseManager/CpStateFrameEmitter.cpp` | Constructor throws off Linux | The HomePlug AV debug frames need `AF_PACKET`, `sockaddr_ll`, `SIOCGIFHWADDR`. EvseManager already catches the error and logs a warning; the option is off by default. | Yes |
| 0027 | `lib/everest/timer/include/everest/timer.hpp` | `duration_cast` to the clock's duration in `timeout_internal()` | `expires_after()` takes `TimerClock::duration`. Nanosecond intervals convert implicitly only where the clock counts nanoseconds (libstdc++), not with libc++, where `system_clock` counts microseconds. `interval_internal()` already casts. | Yes |
| 0028 | `framework/src/CMakeLists.txt` | Link `eventfd`, `signalfd` into `manager` on QNX | Separate libraries on QNX. | Yes |
| 0029 | `framework/src/system_unix.cpp` | `extern "C"` around `<sys/signalfd.h>` on QNX | No C++ guard in that header, like `timerfd.h` (0024). | Yes |
| 0030 | `io/src/event/fd_event_handler.cpp` | On QNX, `get_poll_fd()` returns an eventfd that a watcher thread signals while the epoll set has unhandled events | **QNX 8.0 epoll cannot be nested.** An epoll fd added to another epoll set is never reported ready, and `epoll_wait` on the outer set ignores its timeout (repro in `evidence/qnx-nested-epoll-*.c`). QNX's epoll is a resource manager running as threads in the process (`epoll-mgr.c` in the backtraces). Also, an `epoll_ctl()` in one thread does not wake an `epoll_wait()` in another, so each change wakes the watcher. Without this the framework's MQTT client never sent CONNECT. The `epoll_wait()` buffer now has a fixed size (64 events) on all platforms: the watcher is started by whichever thread first asks for the descriptor, and resizing the buffer then could free memory another thread's `epoll_wait()` was writing to. On QNX the destructor removes every descriptor from the epoll set before closing: QNX's epoll does not drop a closed descriptor from its sets, and a late notification for it faulted in epoll's own thread (`_epoll_interest_fd_ionotify_handler`) when the manager exited. Otherwise the Linux path is unchanged. New test `nested_handler_wakes_the_outer_handler_and_lets_it_time_out`: passes on QNX with the patch, hangs without it. | Yes, after review of the thread design |
| 0031 | `framework/src/manager.cpp`, `src/system_unix.cpp` | The manager builds each module's executable path, argv, complete environment and error message before `fork()`; the child only calls `execve()` | Between `fork()` and `exec()` the child of a multithreaded process may only call async-signal-safe functions. The child allocated (`std::string`, `fmt::format`, `setenv()`). glibc resets its allocator in the child; QNX's does not, so a fork during another thread's `malloc` left the child a broken heap: `malloc` aborted in `unlink_first_small_chunk` (core of the manager image, one thread). Measured with 2 modules on QNX: 61/70 clean starts before, 45/45 after; 0030's buffer fix alone gave 23/30. | Yes |
| 0032 | `io/test/CMakeLists.txt` | Leave CAN, netlink and TUN/TAP tests out on QNX; skip the standalone TLS test target | The six Linux-interface tests use Linux UAPI headers or symbols from excluded sources. The TLS test runner also includes Linux-only `<linux/limits.h>`. Linux builds retain all tests. | Yes |
| 0033 | `modules/EnergyManagement/DepotReady/`, `lib/everest/depotready/` | The DepotReady departure-aware energy-management module | A feature, not a port fix: see `docs/depotready-design.md`. | After discussion with EVerest |
| 0034 | `framework/include/utils/parent_death.hpp`, `lib/parent_death.cpp`, `lib/runtime.cpp`, `src/system_unix.cpp` | On QNX the manager exports a channel as `EV_PARENT_DEATH_CHANNEL`; each C++ module connects to it and gets a `_PULSE_CODE_COIDDEATH` pulse when the manager ends, then raises `SIGTERM` on itself | Replaces `PR_SET_PDEATHSIG` with QNX message passing (see below). Linux unchanged. JavaScript and Python modules do not watch the channel yet. Test added. | Yes |

The series compiles with no warnings at `-Wall -Wextra` on both Linux (GCC 16) and QNX. `socket/socket.cpp` was checked on QNX with `g++ -std=c++17 -Wall -Wextra -fsyntax-only` (was 23 errors, now none).

## Modules stop when the manager dies (patch 0034)

On Linux the manager forks each module with `prctl(PR_SET_PDEATHSIG, SIGTERM)`, so the kernel signals the module if the manager is killed or crashes. QNX has no such call. It has something better suited: the kernel tracks every connection to a channel, and tells the connecting process when the channel's owner goes away.

1. The manager creates one channel (`ChannelCreate(0)`) and adds `EV_PARENT_DEATH_CHANNEL=<pid>:<chid>` to the environment it prepares for each module before `fork()` (see 0031). Nobody receives on that channel.
2. `ModuleLoader::initialize()` in the module creates its own channel with `_NTO_CHF_COID_DISCONNECT | _NTO_CHF_PRIVATE`, connects to the manager's channel with `ConnectAttach(..., _NTO_SIDE_CHANNEL, 0)`, and starts one thread blocked in `MsgReceivePulse()`.
3. When the manager process ends, for any reason including `SIGKILL`, the kernel destroys its channel and delivers `_PULSE_CODE_COIDDEATH` with our connection id. The module logs "The manager process ended, terminating" and raises `SIGTERM` on itself, the same signal `PR_SET_PDEATHSIG` would send.

The thread ignores `COIDDEATH` pulses for the module's other connections (file descriptors are connections on QNX too). If `ConnectAttach()` fails with `ESRCH`, the manager is already gone and the module stops at once, like the existing `getppid()` check. `PROCMGR_EVENT_PROCESS_DEATH` was not used: it reports every process death and needs a privileged ability.

Measured on QNX 8.0 (QEMU x86_64, 4 vCPU, under build load): the child receives the pulse 3.6 to 6.9 ms after `kill -9` of its parent, in five runs; the figure includes the time the shell takes to run `kill`.

## Still to do

| Item | Plan |
|---|---|
| `socket/socket.cpp` | Done in patches 0004 to 0011 |
| CAN, netlink, TUN/TAP | Exclude from the QNX build in `io/src/CMakeLists.txt` (`if(NOT CMAKE_SYSTEM_NAME STREQUAL "QNX")`) |
| mosquitto | Build from `github.com/qnx-ports/mosquitto` |
| `ev-cli` on QNX | Python dependency `rpds-py` needs the `qnx-ports/target-lexicon` fork (in progress) |
| Framework `prctl` uses | See `docs/porting-inventory.md` §4 |
| Runtime behavior | Run EVerest's io unit tests on the QNX target |
