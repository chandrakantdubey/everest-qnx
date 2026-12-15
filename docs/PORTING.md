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
| Still failing (9) | `socket/socket` (Linux-only includes), `mqtt/mosquitto_cpp` (needs mosquitto, not packaged on QNX), and 7 Linux-only features: `can/can_payload`, `can/socket_can_handler`, `netlink/device_watcher`, `netlink/neighbor_table`, `netlink/route_parser`, `netlink/vcan_netlink_manager`, `tun_tap/tap_handler` |

The event loop works on QNX: `event_fd`, `timer_fd`, `fd_event_client`, `fd_event_sync_interface` and, with patch 0001, `fd_event_handler` all compile. Runtime tests are the next step (`needs-qnx-run`).

## Patches

| # | File | Change | Why | Upstream? |
|---|---|---|---|---|
| 0001 | `io/src/event/fd_event_handler.cpp` | `#define EPOLLRDHUP 0` when it isn't defined | QNX's epoll has no `EPOLLRDHUP`. With 0, `read_hungup` is never requested or reported; a peer that closes is seen as `EPOLLHUP` or a zero-length read. | Yes |
| 0002 | `io/src/mdns/mdns.cpp` | `#include <sys/socket.h>` | `AF_INET`/`AF_INET6` were only declared because glibc's `<arpa/inet.h>` includes it indirectly. Portability bug on any non-glibc system. | Yes |
| 0003 | `io/src/serial/serial.cpp` | `set_extproc_flag()` returns `false` when `EXTPROC` is undefined | `EXTPROC` is a Linux/BSD termios extension. Returning `false` matches the documented contract ("false otherwise"). The PTY then reports that packet/extproc mode is unavailable, instead of the file failing to build. | Yes |

Each patch compiles with no warnings at `-Wall -Wextra` on both Linux (GCC 16) and QNX.

## Still to do

| Item | Plan |
|---|---|
| `socket/socket.cpp` | Guard the Linux-only parts (`asm-generic/socket.h`, `linux/if_packet.h`, `linux/if_tun.h`, raw `AF_PACKET` sockets, TAP creation, `SIOCGIFHWADDR`, `SO_BINDTODEVICE`, `TCP_USER_TIMEOUT`) per function, keeping TCP/UDP helpers available on QNX |
| CAN, netlink, TUN/TAP | Exclude from the QNX build in `io/src/CMakeLists.txt` (`if(NOT CMAKE_SYSTEM_NAME STREQUAL "QNX")`) |
| mosquitto | Build from `github.com/qnx-ports/mosquitto` |
| `ev-cli` on QNX | Python dependency `rpds-py` needs the `qnx-ports/target-lexicon` fork (in progress) |
| Framework `prctl` uses | See `docs/porting-inventory.md` §4 |
| Runtime behavior | Run EVerest's io unit tests on the QNX target |
