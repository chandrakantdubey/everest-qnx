# Building and Running `everest-qnx`

This guide documents the exact pinned toolchain, QEMU target, dependencies, build commands, and observed verification outputs for `everest-qnx`. Steps that have not yet been executed end-to-end on QNX are marked **TODO**.

---

## 1. Pinned Versions and Verified Environment

| Component | Version / Detail | Source |
|---|---|---|
| **EVerest** | `2026.10.1` (`https://github.com/EVerest/EVerest`) | `scripts/versions.env` |
| **QNX SDP** | `8.0` (`com.qnx.qnx800_1` at `~/qnx800`), `qcc` compiler `12.2.0` (`gcc_ntox86_64`, `gcc_ntoaarch64le`, `_cxx`, `_gpp` variants) | Host SDP installation |
| **QNX target (QEMU)** | QNX `8.0.0` Quick Start Target Image (`QNX qnxqemu 8.0.0 2026/06/05-16:26:03EDT x86pc x86_64`), `8.0.5` package set | `docs/PORTING.md`, `docs/qnx-python-deps.md`, PR `#8` |
| **QNX guest toolchain** | Native `g++` (QNX `clang 22`), `cmake 4.4.2`, `ninja`, `python3 3.14.11`, `git`, `apk` | `docs/PORTING.md`, `docs/qnx-python-deps.md` |
| **QNX host runner** | Fedora 45, QEMU `11.1.3` with KVM (`-smp 4 -m 3G`, user-mode networking) | `scripts/run-qsti.sh`, PR `#2` |
| **Linux reference host** | Ubuntu 24.04 (also verified on Fedora with GCC 16) | `AGENTS.md`, `docs/PORTING.md` |
| **QNX `ev-cli` build** | `rpds-py 2026.9.1`, `qnx-ports/target-lexicon 0.13.5` (`c187b2988dde31b3aad13985f482335f6f4f8968`), `libc 0.2.190`, Rust/Cargo `1.99.1`, `maturin 1.16.0`, `ev-dev-tools 0.8.1` | `scripts/qnx-python-deps.sh`, `docs/qnx-python-deps.md` |

---

## 2. Fetch EVerest and Apply QNX Patches

From the repository root:

```bash
scripts/fetch-everest.sh
scripts/apply-patches.sh
```

- `scripts/fetch-everest.sh` clones `EVerest` at tag `2026.10.1` into `upstream/EVerest` (gitignored).
- `scripts/apply-patches.sh` applies `patches/everest/series` (`0001`–`0012`) onto branch `everest-qnx` inside `upstream/EVerest`. Use `scripts/apply-patches.sh --reset` to discard local changes in `upstream/EVerest` and re-apply cleanly.

Observed output (from PR `#7` / PR `#10`):

```text
scripts/apply-patches.sh --reset   -> applied 12 patch(es) on branch everest-qnx
scripts/apply-patches.sh           -> all 12 patch(es) already applied
```

---

## 3. Boot and Access the QNX 8.0 QEMU Target

> **QNX license note:** Only run QNX SDP / QSTI commands on machines covered by your QNX license. Never commit QNX SDP files, disk images (`*.ifs`, `*.vmdk`), or license keys.

### Host prerequisites

- `qemu-system-x86_64` with readable `/dev/kvm`
- `sshpass` (`dnf install sshpass` / `apt install sshpass`)
- Unpacked QSTI image under `$HOME/qnx800/images/qemu/qemu/output/` (`ifs.bin`, `disk-qemu.vmdk`), or set `QSTI_DIR`.

### Start, inspect, and access the guest

`scripts/run-qsti.sh` boots QEMU with user-mode networking (`hostfwd` SSH on `127.0.0.1:2222`, plus `8080:8080` and `1883:1883` by default):

```bash
scripts/run-qsti.sh start
scripts/run-qsti.sh status
scripts/run-qsti.sh ssh 'uname -a'
scripts/run-qsti.sh scp <local-file> qnx:/tmp/
scripts/run-qsti.sh stop
```

Observed output (PR `#2`, PR `#5`, PR `#8`):

```text
$ scripts/run-qsti.sh start
started (pid ...). Waiting for SSH on 127.0.0.1:2222 ...
ready after ~12s: ssh -p 2222 qnxuser@127.0.0.1 (password: qnxuser)

$ scripts/run-qsti.sh ssh 'uname -a'
QNX qnxqemu 8.0.0 2026/06/05-16:26:03EDT x86pc x86_64

$ scripts/run-qsti.sh ssh 'curl -4 -sI https://repo.oss.qnx.com/8.0.5/qnx-extra/x86_64/APKINDEX.tar.gz'
HTTP/2 200
```

Exact QEMU invocation used by `scripts/run-qsti.sh` (from `scripts/run-qsti.sh:68-77`):

```bash
qemu-system-x86_64 \
  --enable-kvm --cpu host -smp "$QSTI_CPUS" -m "$QSTI_MEM" \
  -drive file=output/disk-qemu.vmdk,if=ide,id=drv0 \
  -netdev "user,id=net0,${fwd}" \
  -device virtio-net-pci,netdev=net0,mac=52:54:00:cf:bf:ed \
  -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 \
  -kernel output/ifs.bin \
  -display none -vga none -monitor none \
  -serial "file:$CONSOLE" \
  -pidfile "$PIDFILE" -daemonize
```

---

## 4. Install QNX Guest Packages and `ev-cli`

Install the `epoll`/`eventfd`/`timerfd`/`signalfd` package plus available EVerest C++ dependencies from the QNX `8.0.5` repository (`docs/porting-inventory.md` §7, PR `#10`):

```bash
scripts/run-qsti.sh ssh 'echo qnxuser | sudo -S -p "" apk add \
  qnx-fd-notify-dev boost-dev openssl-dev sqlite-dev libpcap-dev \
  libevent-dev libwebsockets-dev curl-dev nlohmann-json fmt-dev \
  pugixml-dev gtest-dev python3-dev python3-yaml python3-jinja2'
```

To install EVerest's `ev-cli` (`ev-dev-tools`) natively on the QNX guest, first install `rust`, `python3-maturin`, `maturin`, and `python3-setuptools-rust`, then run `scripts/qnx-python-deps.sh` (see [`docs/qnx-python-deps.md`](qnx-python-deps.md)):

```bash
scripts/run-qsti.sh scp scripts/qnx-python-deps.sh qnx:/data/home/qnxuser/work/qnx-python-deps.sh
scripts/run-qsti.sh ssh '/data/home/qnxuser/work/qnx-python-deps.sh /data/home/qnxuser/work/EVerest /data/home/qnxuser/venv-rpds-clean-test'
```

Observed output (from `docs/qnx-python-deps.md` / PR `#8`):

```text
Successfully built rpds-py
Successfully installed rpds-py-2026.9.1
rpds-py import passed
Successfully installed ... ev-dev-tools-0.8.1 ...
usage: ev-cli [-h] [--version] <command> ...
Installed ev-cli in /data/home/qnxuser/venv-rpds-clean-test
```

---

## 5. Build and Test `lib/everest/io` on QNX

### Probe QNX headers

```bash
scripts/run-qsti.sh scp tools/probe-linux-apis.sh qnx:/tmp/
scripts/run-qsti.sh ssh "sh /tmp/probe-linux-apis.sh"
```

### Compile patched `lib/everest/io` sources natively on the guest

From `docs/PORTING.md` and PR `#10`:

```bash
g++ -std=c++17 -O1 -fPIC -Wall -Wextra -c -D_QNX_SOURCE \
  -I lib/everest/io/include -I lib/everest/util/include -I lib/everest/log/include \
  [-I lib/everest/tls -I lib/everest/tls/include] <file>
```

Verified result (`docs/PORTING.md`, PR `#7`, PR `#10`):

- 30 of 42 files in `lib/everest/io/src` compile unchanged; 4 more (`event/fd_event_handler.cpp`, `mdns/mdns.cpp`, `serial/serial.cpp`, `socket/socket.cpp`) compile with 0 warnings after patches `0001`–`0011` (`socket.cpp` syntax check: 23 errors before, 0 errors after).
- Linking `socket.cpp` with a test binary on the QNX guest (`PR #10`) verified TCP/UDP loopback, `get_mac_address("vtnet0") == 52:54:00:cf:bf:ed`, runtime error paths for raw/TAP/`TCP_USER_TIMEOUT`, and `[  PASSED  ] 2 tests.` for the new `platform_socket_test.*` cases.
- **TODO (needs a QNX run):** Link and execute the full `everest_io_tests` binary on QNX once `<sys/timerfd.h>` is wrapped in `extern "C"` for C++ (`timer_fd.cpp`), linked with `-lepoll -leventfd -ltimerfd -lsocket`, and Linux-only CAN/netlink/TUN sources are excluded in CMake.

---

## 6. Cross-Compiling EVerest with `qcc` (TODO)

To cross-compile from Linux with `qcc`:

```bash
source ~/qnx800/qnxsdp-env.sh
qcc -V
```

Observed `qcc -V` targets: `gcc_ntox86_64` (default), `gcc_ntox86_64_cxx`, `gcc_ntox86_64_gpp`, `gcc_ntoaarch64le` (`_cxx`, `_gpp`), compiler `12.2.0`.

- **TODO (needs toolchain file + framework/dep port + QNX run):** Add the `cmake/` `qcc` toolchain file, build `mosquitto` from `qnx-ports/mosquitto`, complete the `framework` / `tls` / `date` patches, cross-build `EVEREST_PACKAGES="base;core;runtime"`, deploy to the QSTI guest via `scripts/run-qsti.sh scp`, and run the simulated charging site under QNX 8.0.

---

## 7. Linux Build, Reference Simulator, and Tests

### Linux EVerest build (from `AGENTS.md`)

Install Ubuntu 24.04 prerequisites:

```bash
sudo apt-get update && sudo apt-get install -y python3-pip python3-venv git rsync wget \
  cmake ninja-build ccache doxygen graphviz build-essential clang-tidy clang-format cppcheck \
  npm nodejs libboost-all-dev libssl-dev libsqlite3-dev curl rfkill libpcap-dev \
  libevent-dev pkg-config libcap-dev libsystemd-dev mosquitto mosquitto-clients jq
```

Build the core EVerest packages on Linux:

```bash
export CPM_SOURCE_CACHE=$HOME/.cache/CPM
cmake -S upstream/EVerest -B build/linux -G Ninja -DEVEREST_PACKAGES="base;core;runtime"
cmake --build build/linux
```

- **TODO:** Record observed Linux `cmake --build build/linux` output once full-package Linux baseline verification is captured here. (For `lib/everest/io` socket/TCP/UDP unit tests on Fedora with GCC 16, PR `#10` recorded `[  PASSED  ] 69 tests.`.)

### Independent reference simulator (`tools/refsim/`)

Requires Python 3 standard library only:

```bash
python3 -m unittest discover -s tools/refsim/tests -v
python3 -m tools.refsim --details
```

Observed result (PR `#6`): `Ran 11 tests in 2.611s` — `OK`.

### Independent run verifier (`tools/verify/`)

Requires Python 3 standard library only (see [`docs/verifier-spec.md`](verifier-spec.md)):

```bash
python3 -m unittest discover -s tools/verify/tests -v
python3 -m tools.verify \
  --spec tools/verify/fixtures/pos_s2a/spec.json \
  --mqtt tools/verify/fixtures/pos_s2a/mqtt.jsonl \
  --log tools/verify/fixtures/pos_s2a/everest.log
```

Observed result (PR `#11`): `Ran 11 tests in 0.031s` — `OK`, and `VERDICT: PASS` (`6/6 ready`) on `pos_s2a`.
