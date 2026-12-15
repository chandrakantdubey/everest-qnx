# Agent guidelines for everest-qnx

These rules apply to every coding agent (Kiro, Codex, Cursor, Antigravity) and to humans. Read them before changing anything.

## What this repository is

The porting layer that brings EVerest to QNX 8.0, plus DepotReady, a departure-aware energy-management strategy for EVerest. EVerest itself is fetched at a pinned release and patched. It is never copied into this repository.

## Ground rules

1. **No upstream source in this repo.**
   - `scripts/fetch-everest.sh` clones EVerest at the pinned tag into `upstream/`, which git ignores.
   - Changes to EVerest go in `patches/everest/` as `git format-patch` files, one logical change per patch, listed in order in `patches/everest/series`.
2. **Patches must be ready for upstream review.** Follow EVerest's own `.clang-format`, `AGENTS.md` and contributing rules. New source files start with:
   ```
   // SPDX-License-Identifier: Apache-2.0
   // Copyright Pionix GmbH and Contributors to EVerest
   ```
   Every patch comes with tests and docs, as EVerest requires.
3. **A human owns every change.** Nothing merges without a human review. Anything submitted upstream carries that human's DCO sign-off (`git commit -s`). Agents never open issues or PRs on EVerest or qnx-ports themselves.
4. **Check QNX behavior; don't assume Linux behavior.** Before using a QNX API, check the installed QNX SDP 8.0 headers (`$QNX_TARGET/usr/include`) or the QNX 8.0 documentation. Where behavior differs from Linux, say so in a code comment and in `docs/PORTING.md`. QNX facts that matter here:
   - sockets need `-lsocket`;
   - default thread stacks are small;
   - opening a directory needs `O_DIRECTORY`.
5. **Never commit** any of these:
   - QNX SDP files or license keys;
   - built images (`*.ifs`, disk images, `mkqnximage` output);
   - credentials or tokens;
   - editor and agent configuration (`.cursor/`, `.kiro/`, `.vscode/`, `.idea/`);
   - planning notes, or references to private planning repositories.
6. **Evidence, not claims.** Every PR description includes:
   - the exact commands you ran, and trimmed output;
   - the target: Linux host, or QNX 8.0.x on QEMU x86_64;
   - the commit SHA;
   - anything that still needs a run on QNX.
7. **Small PRs.** One purpose per PR. Tests pass. No new compiler warnings.

## Pinned versions

| Component | Version |
|---|---|
| EVerest | 2026.10.1 |
| QNX SDP | 8.0.x; the exact version goes in `docs/BUILD.md` once installed |
| Linux build host | Ubuntu 24.04, EVerest's tested distribution |

## Build and test

The scripts are being written. Until they exist, these steps are the intended flow:

```bash
# Linux baseline
scripts/fetch-everest.sh            # EVerest 2026.10.1 -> upstream/EVerest
scripts/apply-patches.sh            # applies patches/everest/series
export CPM_SOURCE_CACHE=$HOME/.cache/CPM
cmake -S upstream/EVerest -B build/linux -G Ninja
cmake --build build/linux

# QNX (only on machines with a licensed QNX SDP 8.0)
source ~/qnx800/qnxsdp-env.sh
scripts/build-qnx.sh x86_64
scripts/deploy-qnx.sh <target-ip>
```

Update this section in the same PR that changes the scripts.

## Branches and commits

- **Branches:** `<area>/<short-name>`, for example `port/io-event-backend` or `depotready/strategy`. Agent tools may use their own default branch prefix.
- **Commit messages:** conventional style, for example `feat(io): ...` or `fix(framework): ...`.
- **Pull requests:** open a PR to `main`. Don't push to `main` directly. Don't force-push a branch someone else is using.

## Machines without the QNX SDP

- Agents on a machine without a QNX SDP do Linux-side work only. Never install the SDP on a machine its license doesn't cover. Linux-side work means:
  - build and test EVerest with our patches on Ubuntu 24.04;
  - the DepotReady strategy and its tests;
  - simulators, verifiers, the dispatcher view, CI and docs.
- System packages, from EVerest's Ubuntu 24.04 guide plus build tools:
  ```bash
  sudo apt-get update && sudo apt-get install -y python3-pip python3-venv git rsync wget \
    cmake ninja-build ccache doxygen graphviz build-essential clang-tidy clang-format cppcheck \
    npm nodejs libboost-all-dev libssl-dev libsqlite3-dev curl rfkill libpcap-dev \
    libevent-dev pkg-config libcap-dev libsystemd-dev mosquitto mosquitto-clients jq
  ```
- Set `CPM_SOURCE_CACHE=$HOME/.cache/CPM` so EVerest's dependencies download once.
- A full EVerest build needs a lot of disk and time, so build only the targets your task needs.
- In the PR, list what still needs verification on QNX. A machine with the SDP runs it.
