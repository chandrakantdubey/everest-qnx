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

The series compiles with no warnings at `-Wall -Wextra` on both Linux (GCC 16) and QNX. `socket/socket.cpp` was checked on QNX with `g++ -std=c++17 -Wall -Wextra -fsyntax-only` (was 23 errors, now none).

## Still to do

| Item | Plan |
|---|---|
| `socket/socket.cpp` | Done in patches 0004 to 0011 |
| CAN, netlink, TUN/TAP | Exclude from the QNX build in `io/src/CMakeLists.txt` (`if(NOT CMAKE_SYSTEM_NAME STREQUAL "QNX")`) |
| mosquitto | Build from `github.com/qnx-ports/mosquitto` |
| `ev-cli` on QNX | Python dependency `rpds-py` needs the `qnx-ports/target-lexicon` fork (in progress) |
| Framework `prctl` uses | See `docs/porting-inventory.md` §4 |
| Runtime behavior | Run EVerest's io unit tests on the QNX target |
