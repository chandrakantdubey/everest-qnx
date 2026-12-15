# everest-qnx

Bring [EVerest](https://github.com/EVerest/EVerest), the Linux Foundation Energy open-source software stack for EV charging stations, to **QNX 8.0**. Add **DepotReady**, departure-aware energy management for fleet depots.

> **Status:** work in progress, started December 15, 2026. Nothing here is ready for production use.

## Goals

1. **EVerest on QNX 8.0.** Build and run EVerest's framework and a simulated charging site on QNX 8.0, starting with x86_64 under QEMU.
2. **DepotReady.** When site power is limited, EVerest's energy manager shares power between chargers without knowing when each vehicle has to leave. DepotReady adds a strategy that:
   - charges vehicles in the order they must depart;
   - checks whether every departure can still be met;
   - reports which vehicle will be short, and by how much.
3. **Give it back.** Platform changes and DepotReady are prepared for review by the EVerest project. QNX packages are prepared for the [QNX open-source package repository](https://github.com/qnx-ports).

## How this repository works

- It doesn't contain or fork EVerest's source. Scripts fetch a pinned EVerest release (2026.10.1), and our changes live in `patches/` as a reviewable patch series.
- QNX SDP files and built QNX images are never committed. You need your own QNX SDP 8.0 installation. It's free for non-commercial use through [QNX Everywhere](https://www.qnx.com/getqnx).

## Planned layout

| Path | Contents |
|---|---|
| `depotready/` | Standalone departure-aware charging planner (C++17, no EVerest dependency) |
| `scripts/` | Fetch EVerest, apply patches, build for Linux and QNX, deploy to a QNX target, run the simulated site |
| `cmake/` | CMake toolchain files for QNX 8.0 (x86_64, aarch64le) |
| `patches/everest/` | Our changes to EVerest, one logical change per patch |
| `config/` | EVerest configurations for the simulated depot |
| `tools/` | Scenario runner, reference simulator, independent verifier |
| `console/` | Dispatcher view |
| `aports/` | APKBUILD drafts for QNX's open-source packages |
| `docs/` | Build instructions, porting notes, architecture, evidence |
| `codelab/` | Tutorial |
| `evidence/` | Logs and reports from runs on QNX |

## Upstream projects

- EVerest: <https://github.com/EVerest/EVerest> (Apache-2.0)
- QNX open-source ports: <https://github.com/qnx-ports>

## License

Apache-2.0, see [LICENSE](LICENSE). Third-party notices are in [NOTICE](NOTICE).
