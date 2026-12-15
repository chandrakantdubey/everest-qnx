id: port-epoll-event-loop-to-qnx
title: Port a Linux epoll/eventfd/timerfd event loop to QNX 8.0
summary: Step-by-step guide to porting a Linux epoll, eventfd, timerfd, and BSD-socket I/O library to QNX 8.0 under QEMU, using EVerest's lib/everest/io as the worked example.
categories: Porting & Open Source
tags: intermediate
platforms: QEMU
published: 2026-12-15
featured: false
status: draft
authors: Chandrakant Dubey
feedback_link: https://github.com/chandrakantdubey/everest-qnx/issues

# Port a Linux epoll/eventfd/timerfd event loop to QNX 8.0

## Overview
Duration: 2:00

Many Linux C++ networking and daemon codebases rely on `epoll`, `eventfd`, `timerfd`, `signalfd`, and Linux-specific socket options. When porting to **QNX 8.0**, you do not automatically need to rewrite the entire event loop from scratch: QNX 8.0 ships a `qnx-fd-notify-dev` package providing `epoll`, `eventfd`, `timerfd`, and `signalfd` headers and implementations.

In this codelab, you will use [EVerest](https://github.com/EVerest/EVerest) `2026.10.1` (`lib/everest/io`) as a worked example to:

1. Boot the QNX 8.0 Quick Start Target Image (QSTI) under QEMU/KVM and install `qnx-fd-notify-dev`.
2. Probe which Linux APIs compile on QNX 8.0 and separate real gaps from non-issues.
3. Patch the single `epoll` flag EVerest hits (`EPOLLRDHUP`).
4. Fix two non-Linux portability bugs hidden by glibc (`<sys/socket.h>` and `EXTPROC`).
5. Handle BSD/QNX socket differences (`SO_BINDTODEVICE`, `IP_UNICAST_IF`, `ifr_addr`, `getifaddrs()`/`AF_LINK`, and `sa_family_t` / `IPV6_JOIN_GROUP`).
6. Compile and verify the ported sources on the QNX target.

### What you'll need

- A non-commercial or commercial **QNX SDP 8.0** installation (`~/qnx800`) and the unpacked **QNX 8.0 Quick Start Target Image (QSTI)** for `x86_64` under QEMU/KVM.
- A Linux host with `git`, `sshpass`, `qemu-system-x86_64`, and `/dev/kvm`.
- A clone of `everest-qnx` with EVerest `2026.10.1` fetched:

```bash
scripts/fetch-everest.sh
```

> **Note on sources:** Every command and output shown below comes from verified runs recorded in `docs/PORTING.md`, `docs/porting-inventory.md`, `patches/everest/0001`–`0012`, and PRs `#2`, `#5`, `#7`, `#8`, `#10` of `everest-qnx`. Steps not yet executed end-to-end on QNX are explicitly marked **TODO**.

---

## Step 1 — Boot the target and install `qnx-fd-notify-dev`
Duration: 4:00

The QSTI QEMU image defaults to a `virbr0` bridge, which can block outbound internet access behind host firewalls. `scripts/run-qsti.sh` launches QEMU/KVM with user-mode networking (`-netdev user,...`), forwards host port `2222` to guest port `22`, and avoids root or bridge changes.

Start the VM and verify the guest OS and package repository access:

```bash
scripts/run-qsti.sh start
scripts/run-qsti.sh ssh 'uname -a'
scripts/run-qsti.sh ssh 'curl -4 -sI https://repo.oss.qnx.com/8.0.5/qnx-extra/x86_64/APKINDEX.tar.gz'
```

Observed output (from PR `#2` and PR `#8` / `docs/qnx-python-deps.md`):

```text
started (pid ...). Waiting for SSH on 127.0.0.1:2222 ...
ready after ~12s: ssh -p 2222 qnxuser@127.0.0.1 (password: qnxuser)
QNX qnxqemu 8.0.0 2026/06/05-16:26:03EDT x86pc x86_64
HTTP/2 200
```

Now install the `epoll`, `eventfd`, `timerfd`, and `signalfd` headers and library on the guest (`qnxuser` has `sudo` with password `qnxuser`):

```bash
scripts/run-qsti.sh ssh 'echo qnxuser | sudo -S -p "" apk add qnx-fd-notify-dev'
```

> **Tip:** The QSTI guest already includes `clang` (invoked as `g++` / `gcc`, QNX clang 22), `cmake` (`4.4.2`), `ninja`, `python3`, and `git`, so you can compile-probe and test natively on the target before setting up cross-compilation.

---

## Step 2 — Probe which Linux APIs compile on QNX
Duration: 5:00

Before editing code, measure what actually compiles on the target headers rather than guessing from Linux behavior. `tools/probe-linux-apis.sh` writes tiny C++ snippets for 33 Linux APIs used across EVerest and compiles each with `g++ -std=c++17 -fsyntax-only`.

Run the probe on the QNX guest:

```bash
scripts/run-qsti.sh scp tools/probe-linux-apis.sh qnx:/tmp/
scripts/run-qsti.sh ssh "sh /tmp/probe-linux-apis.sh"
```

Measured results on QNX 8.0 (`8.0.5` package set, `qnx-fd-notify-dev` installed), recorded in `docs/porting-inventory.md`:

| API group | QNX compile status | Notes |
|---|---|---|
| `epoll_create1`, `epoll_ctl`, `epoll_wait`, `EPOLL_CLOEXEC` | **OK** | Present in `<sys/epoll.h>` via `qnx-fd-notify-dev` |
| `EPOLLIN`, `EPOLLOUT`, `EPOLLERR`, `EPOLLHUP`, `EPOLLPRI` | **OK** | Present |
| `EPOLLRDHUP`, `EPOLLET`, `EPOLLONESHOT` | **MISSING** | EVerest uses level-triggered `epoll` and never uses `EPOLLET` or `EPOLLONESHOT` |
| `eventfd`, `eventfd_read`, `eventfd_write`, `EFD_NONBLOCK`, `EFD_CLOEXEC`, `EFD_SEMAPHORE` | **OK** | Present in `<sys/eventfd.h>` |
| `timerfd_create`, `timerfd_settime`, `TFD_NONBLOCK` | **OK** | Present in `<sys/timerfd.h>` |
| `signalfd` | **OK** | Header and function compile |
| `SOCK_NONBLOCK`, `SOCK_CLOEXEC`, `MSG_NOSIGNAL`, `accept4` | **OK** | Present in `<sys/socket.h>` |
| `pipe2` (without `O_DIRECT`) | **OK** | `O_DIRECT` itself is missing |
| `prctl` (`PR_SET_NAME`, `PR_SET_PDEATHSIG`, `PR_CAP_AMBIENT`), `<linux/capability.h>`, `CLOCK_BOOTTIME`, `CLOCK_MONOTONIC_COARSE` | **MISSING** | Process control and time helpers (`lib/everest/framework`, `helpers`) |
| `AF_PACKET`, `<linux/if_packet.h>`, `SIOCGIFHWADDR`, `/dev/net/tun`, `<linux/if_tun.h>`, `<linux/can.h>`, `<linux/netlink.h>` | **MISSING** | Linux-only hardware/virtual interfaces |

Observed output on the QNX 8.0.0 guest after `apk add qnx-fd-notify-dev` (first 15 of 33 lines from `sh /tmp/probe-linux-apis.sh`; full 33-API results are in `docs/porting-inventory.md`):

```text
OK      epoll_create1/epoll_ctl/epoll_wait
OK      EPOLLIN|OUT|ERR|HUP|PRI
MISSING EPOLLRDHUP  (use of undeclared identifier 'EPOLLRDHUP')
MISSING EPOLLET  (use of undeclared identifier 'EPOLLET')
MISSING EPOLLONESHOT  (use of undeclared identifier 'EPOLLONESHOT')
OK      eventfd/eventfd_read/write + EFD_*
OK      timerfd_create/settime + TFD_NONBLOCK
OK      signalfd
MISSING <sys/prctl.h> prctl(PR_SET_NAME)  ('sys/prctl.h' file not found)
OK      pthread_setname_np
MISSING pipe2 + O_DIRECT  (use of undeclared identifier 'O_DIRECT')
OK      accept4
OK      SOCK_NONBLOCK|SOCK_CLOEXEC
OK      MSG_NOSIGNAL
MISSING CLOCK_BOOTTIME  (use of undeclared identifier 'CLOCK_BOOTTIME')
```

Notice the key takeaway for `lib/everest/io`: EVerest's `FdEventHandler` uses **level-triggered** `epoll`, never edge-triggered `EPOLLET` or `EPOLLONESHOT`. The only `epoll` symbol missing on QNX is `EPOLLRDHUP`.

---

## Step 3 — Fix the one epoll gap EVerest hits: `EPOLLRDHUP`
Duration: 5:00

EVerest's event handler (`lib/everest/io/src/event/fd_event_handler.cpp`) maps `EPOLLRDHUP` to an internal `read_hungup` event flag. On QNX 8.0 (`qnx-fd-notify`), `<sys/epoll.h>` defines `EPOLLIN`, `EPOLLOUT`, `EPOLLPRI`, `EPOLLERR`, and `EPOLLHUP`, but does **not** define `EPOLLRDHUP`.

Why `#define EPOLLRDHUP 0` is safe here (from `patches/everest/0001-fix-io-build-fd_event_handler-where-epoll-has-no-EPO.patch` and `docs/PORTING.md`):

- Bitwise-ORing `0` into the `events` mask in `epoll_ctl` neither sets any stray flag nor corrupts valid event bits.
- Bitwise-ANDing a returned `events` mask with `0` is always false, so `read_hungup` is never reported.
- When a remote peer closes its write side on QNX, the socket becomes readable and either triggers `EPOLLHUP` or returns `0` bytes from `read()`/`recv()`, which EVerest's callers already treat as EOF.

Patch `0001` in `patches/everest/0001-fix-io-build-fd_event_handler-where-epoll-has-no-EPO.patch`:

```cpp
// Some epoll implementations, for example QNX 8.0's, do not define EPOLLRDHUP. With 0 the
// read_hungup event is never requested or reported there; a peer that closes its write side
// is then seen as EPOLLHUP or as a zero-length read, which callers already handle.
#ifndef EPOLLRDHUP
#define EPOLLRDHUP 0
#endif
```

Compile `fd_event_handler.cpp` on the QNX guest (command from `docs/PORTING.md`):

```bash
g++ -std=c++17 -O1 -fPIC -Wall -Wextra -c -D_QNX_SOURCE \
  -I lib/everest/io/include -I lib/everest/util/include -I lib/everest/log/include \
  lib/everest/io/src/event/fd_event_handler.cpp
```

Result (from `docs/PORTING.md` and PR `#7`): compiles with **0 warnings** at `-Wall -Wextra` on both QNX clang 22 and Linux GCC 16.

---

## Step 4 — Two portability bugs that glibc hides: `<sys/socket.h>` and `EXTPROC`
Duration: 5:00

Porting to a non-glibc libc immediately exposes latent portability assumptions that Linux headers hide. EVerest's `lib/everest/io` had two of them:

### 1. Missing `#include <sys/socket.h>` in `mdns.cpp`

`lib/everest/io/src/mdns/mdns.cpp` uses `AF_INET` and `AF_INET6` while including `<arpa/inet.h>` without `<sys/socket.h>`. On Linux, glibc's `<arpa/inet.h>` happens to pull in `<sys/socket.h>` transitively; QNX's `<arpa/inet.h>` follows POSIX and does not.

Fix (`patches/everest/0002-fix-io-include-sys-socket.h-for-AF_INET-in-mdns.cpp.patch`):

```cpp
#include "everest/io/mdns/mdns.hpp"
#include <arpa/inet.h>
#include <sys/socket.h>
```

### 2. Missing `EXTPROC` in `serial.cpp`

`lib/everest/io/src/serial/serial.cpp` implements `set_extproc_flag(int fd)`, which enables external packet processing on a PTY via `tio.c_lflag |= EXTPROC`. `EXTPROC` is a Linux/BSD `termios` extension that does not exist on QNX.

Instead of failing to compile (or silently pretending the mode succeeded), patch `0003` (`patches/everest/0003-fix-io-report-failure-instead-of-failing-to-build-wh.patch`) leaves `termios` unchanged and returns `false` — matching `set_extproc_flag()`'s documented contract ("`false` otherwise"):

```cpp
#ifdef EXTPROC
    tio.c_lflag |= EXTPROC;
#else
    // EXTPROC is a Linux/BSD termios extension. Without it (for example on QNX) leave the
    // terminal settings unchanged and report that the flag could not be set.
    return false;
#endif
```

With patches `0001`–`0003` applied (`scripts/apply-patches.sh`), all three files (`fd_event_handler.cpp`, `mdns.cpp`, `serial.cpp`) compile with **0 warnings** at `-Wall -Wextra` on both QNX and Linux (PR `#7`).

---

## Step 5 — BSD socket differences on QNX
Duration: 8:00

Even when POSIX sockets exist, BSD-derived stacks like QNX's `io-sock` differ from Linux in socket options, `ioctl` structs, link-layer address lookup, and `sockaddr` field widths.

### 1. Device-bound sockets, netmasks, and MAC addresses (`socket.cpp`, patches `0004`–`0012`)

Compiling EVerest `2026.10.1`'s `lib/everest/io/src/socket/socket.cpp` on QNX initially produced **23 errors** across 9 functions (PR `#10` and `docs/PORTING.md`). Patches `0004`–`0012` resolve every one:

| Linux construct | QNX 8.0 reality | Fix in `patches/everest/` |
|---|---|---|
| `<asm-generic/socket.h>`, `<linux/if_packet.h>`, `<linux/if_tun.h>` | Headers do not exist | Guard with `#ifdef __linux__` (`0004`) |
| `SO_BINDTODEVICE` | Not defined | `apply_so_bindtodevice()` returns `false`, triggering the existing source-address bind fallback; mDNS sockets skip it because multicast group + `IP_MULTICAST_IF` already pick the interface (`0005`) |
| `IP_UNICAST_IF`, `IPV6_UNICAST_IF` | Not defined (`IP_MULTICAST_IF` only steers multicast) | `apply_unicast_if()` returns `false`; IPv4 sockets fall back to binding the interface address, while IPv6 sockets given a device name fail at `bind()` (`0006`) |
| `SIOCSIFNETMASK` with `ifr_netmask` | QNX has no `ifr_netmask` field | Write the mask into `ifr.ifr_addr` (the same union member on Linux, `0009`) |
| `SIOCGIFHWADDR` / `ifr_hwaddr` | Not defined on QNX/BSD | Read the `AF_LINK` entry from `getifaddrs()` with `<net/if_dl.h>`, casting `ifa_addr` to `struct sockaddr_dl const*` and copying `LLADDR(link)` (`0011`) |
| `AF_PACKET` raw socket, `TCP_USER_TIMEOUT`, `/dev/net/tun` (`IFF_TAP`) | Linux-only kernel interfaces | Throw `std::runtime_error` with a clear message (`0007`, `0008`, `0010`); covered by `platform_socket_test` (`0012`) |

Here is the QNX/BSD `get_mac_address()` implementation from patch `0011`:

```cpp
#ifndef __linux__
    (void)fd;
    struct ifaddrs* list = nullptr;
    if (getifaddrs(&list) == -1) {
        throw std::runtime_error("Cannot get MAC address for interface: " + if_name + " with getifaddrs()");
    }
    handle_disposer<ifaddrs, freeifaddrs> list_disposer(list);

    for (auto const* entry = list; entry != nullptr; entry = entry->ifa_next) {
        if (entry->ifa_addr == nullptr or entry->ifa_addr->sa_family != AF_LINK or if_name != entry->ifa_name) {
            continue;
        }
        auto const* link = reinterpret_cast<struct sockaddr_dl const*>(entry->ifa_addr);
        MacAddress addr;
        if (link->sdl_alen != addr.size()) {
            throw std::runtime_error("Interface " + if_name + " has no 6 byte link-layer address");
        }
        std::memcpy(addr.data(), LLADDR(link), addr.size());
        return addr;
    }
    throw std::runtime_error("Cannot get MAC address for interface: " + if_name + ": no link-layer entry");
#endif
```

### 2. `sa_family_t` width and `IPV6_JOIN_GROUP` (BSD socket pitfall in `lib/everest/tls`)

When porting EVerest's TLS/UDP multicast helpers (`lib/everest/tls/src/tls.cpp` at lines 1898, 1922, and 1931 in tag `2026.10.1`), two classic BSD-vs-Linux socket differences appear:

1. **`sa_family_t` is 8 bits (`_Uint8t`) on QNX/BSD, not 16 bits (`uint16_t`):**
   On Linux, `sa_family_t` is `unsigned short` (16 bits). On QNX/BSD, `sockaddr` begins with `{sa_len (8-bit), sa_family (8-bit)}`, so `AF_INET6` (`int`) inside a braced initializer like `sockaddr_in6 source_address = {AF_INET6, htons(source_port), ...};` triggers a C++ narrowing-conversion error (`int` to `sa_family_t` / `_Uint8t`). Writing `static_cast<sa_family_t>(AF_INET6)` (or zero-initializing and setting `.sin6_family = AF_INET6`) avoids both narrowing and field-order assumptions.
2. **`IPV6_JOIN_GROUP` vs `IPV6_ADD_MEMBERSHIP`:**
   RFC 3493 / POSIX / BSD / QNX define `IPV6_JOIN_GROUP` in `<netinet/in.h>`, whereas glibc also provides the older alias `IPV6_ADD_MEMBERSHIP`. Using `IPV6_JOIN_GROUP` (with `#ifndef IPV6_ADD_MEMBERSHIP` fallback if needed) works everywhere.

> **TODO (needs patch + QNX run):** Patching and compiling `lib/everest/tls/src/tls.cpp` on QNX is tracked as part of linking `everest_io` and `framework` together.

---

## Step 6 — Link QNX's notify libraries and guard `<sys/timerfd.h>` for C++
Duration: 4:00

Even when `epoll`, `eventfd`, and `timerfd` headers compile cleanly in `-fsyntax-only` or object-compile (`-c`) checks, two QNX-specific link requirements appear as soon as you build an executable:

1. **Link `-lepoll -leventfd -ltimerfd` (plus `-lsocket` for sockets):**
   On Linux, `epoll_*`, `eventfd*`, and `timerfd_*` live in `libc`. On QNX 8.0 (`qnx-fd-notify`), they live in separate libraries (`libepoll`, `libeventfd`, `libtimerfd`), so targets that use them must link `-lepoll -leventfd -ltimerfd` explicitly.
2. **Wrap `<sys/timerfd.h>` in `extern "C"` for C++:**
   In QNX 8.0's `qnx-fd-notify-dev` headers, `<sys/epoll.h>` and `<sys/eventfd.h>` include `extern "C"` guards, while `<sys/timerfd.h>` does **not**. Compiling C++ code that includes `<sys/timerfd.h>` directly emits a reference to the C++-mangled symbol `timerfd_create(int, int)`, which fails to link against `libtimerfd` (`C` linkage).

Minimal reproducer (reproduced on the QNX 8.0 guest, PR `#10` / PR `#13` review):

```cpp
// t.cpp
#include <sys/timerfd.h>

int main() {
    return timerfd_create(CLOCK_MONOTONIC, 0) < 0 ? 1 : 0;
}
```

Building with `g++ t.cpp -ltimerfd` fails with an undefined reference to C++-mangled `timerfd_create(int, int)`. Wrapping the header in `extern "C"` on QNX resolves the linkage mismatch:

```cpp
#ifdef __QNX__
extern "C" {
#include <sys/timerfd.h>
}
#else
#include <sys/timerfd.h>
#endif
```

---

## Step 7 — Build and test on the target; check that it worked
Duration: 6:00

Apply the patch series in `everest-qnx` and verify compilation and runtime tests.

### 1. Apply the patch series

```bash
scripts/apply-patches.sh --reset
```

Observed output (extended from 3 patches in PR `#7` to 12 patches in PR `#10`):

```text
applied 12 patch(es) on branch everest-qnx
```

### 2. Compile `lib/everest/io/src` on QNX

Each source file in `lib/everest/io/src` was compiled individually on the QNX 8.0 guest (`docs/PORTING.md`, PR `#7`, PR `#10`):

```bash
g++ -std=c++17 -O1 -fPIC -Wall -Wextra -c -D_QNX_SOURCE \
  -I lib/everest/io/include -I lib/everest/util/include -I lib/everest/log/include \
  [-I lib/everest/tls -I lib/everest/tls/include] <file>
```

And `socket.cpp` specifically (PR `#10`):

```bash
g++ -std=c++17 -Wall -Wextra -fsyntax-only -I io/include -I util/include -I log/include socket.cpp
```

Observed results (`docs/PORTING.md`, PR `#7`, PR `#10`):

- **30 of 42** files in `lib/everest/io/src` compile unchanged (`event_fd`, `timer_fd`, `fd_event_client`, `fd_event_sync_interface`, `tcp/`, `udp/`, `tls/`, `mdns/mdns_socket`, `mqtt/mqtt_client`, `utilities/*`, ...).
- **4 more** (`event/fd_event_handler.cpp`, `mdns/mdns.cpp`, `serial/serial.cpp`, `socket/socket.cpp`) compile with **0 warnings** after patches `0001`–`0011` (`socket.cpp` went from **23 errors** to **no output**).
- **8 remaining files** are `mqtt/mosquitto_cpp` (needs `mosquitto` built from `qnx-ports/mosquitto`) and 7 Linux-only modules (`can/*`, `netlink/*`, `tun_tap/*`) to exclude on QNX.

### 3. Runtime verification on QNX and Linux (PR `#10`)

Linking `socket.cpp` with a test program on the QNX 8.0 guest (`apk add gtest-dev`) produced:

```text
mac vtnet0 = 52:54:00:cf:bf:ed        (ifconfig vtnet0: ether 52:54:00:cf:bf:ed)
expected: Cannot get MAC address for interface: nonexistent0: ... no link-layer entry
tcp got: hello
user_timeout: TCP_USER_TIMEOUT is not supported on this platform
udp got: udp!
udp client bound to device vtnet0 ok   (source-address fallback)
raw: Could not open raw socket on vtnet0: not supported on this platform
tap: create_tap_device: TAP devices are not supported on this platform: tap0
```

And the 2 new `platform_socket_test.*` gtest cases passed on the QNX guest (`[  PASSED  ] 2 tests.`), while 69 `io` tests (`socket_test`, `udp_client_v6_test`, `udp_unconnected_socket_test`, `udp_dualstack_server_socket_test`, `tcp_bind_options_test`, `client_connect_error_test`, `endpoint_test`) passed on Linux (`[  PASSED  ] 69 tests.`).

### 4. Full `everest_io_tests` binary on QNX

> **TODO (needs a QNX run):** Apply the `extern "C"` `<sys/timerfd.h>` fix in `lib/everest/io/src/event/timer_fd.cpp`, link against `-lepoll -leventfd -ltimerfd -lsocket`, and run the full `everest_io_tests` binary on the QNX guest to verify `FdEventHandler`, `event_fd`, and `timer_fd` end-to-end at runtime.

---

## Step 8 — What's next
Duration: 2:00

With `lib/everest/io`'s event loop and socket layer compiling and verified for TCP/UDP on QNX 8.0, the next steps in `everest-qnx` are:

1. Resolve the `timerfd_create(int, int)` linkage issue and run the full `everest_io_tests` suite on the QNX guest.
2. Exclude CAN, netlink, and TUN/TAP sources from `lib/everest/io/src/CMakeLists.txt` when `CMAKE_SYSTEM_NAME STREQUAL "QNX"`.
3. Port the remaining `lib/everest/framework` and `lib/everest/tls` gaps (`prctl` replacements, `pipe2` without `O_DIRECT`, `SA_RESTART`, `sa_family_t` / `IPV6_JOIN_GROUP` in `tls.cpp`, and `date.cpp`).
4. Cross-compile with `qcc`, build `mosquitto`, and run the simulated charging depot on QNX 8.0.
