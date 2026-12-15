# Architecture: EVerest + DepotReady on QNX 8.0

This document shows how EVerest's modules, the `DepotReady` planner, and the Linux-side verification and replay tools fit together, and which pieces currently run on **QNX 8.0** versus **Linux**.

```mermaid
flowchart TB
    subgraph QNX["QNX 8.0 x86_64 (QEMU/KVM) — Port & Target Runtime"]
        MGR["EVerest Manager / Framework (libframework.so, libeverest_io.so — builds & links)"]
        MQTT["Mosquitto MQTT Broker (porting / SIL session in progress)"]
        subgraph SIL["Simulated AC Site (config/qnx-sil-ac-basic.yaml — in progress)"]
            EV["EvManager (Simulated EV)"]
            YETI["YetiSimulator (BSP + Powermeter)"]
            EVSE["EvseManager (evse_manager)"]
            AUTH["Auth + DummyTokenProvider / Validator"]
            ENODE["EnergyNode (site + charger nodes)"]
            EM["EnergyManager (BrokerFastCharging)"]
            DRMOD["DepotReady Module (in review, PR #21)"]
            DRLIB["depotready/ C++17 Planner (14/14 tests pass on QNX)"]
        end
    end

    subgraph LINUX["Linux Host — Build, Simulation, Replay & Verification"]
        REFSIM["tools/refsim/ (Exact Python Simulator: S1/S2, 5 policies)"]
        CONSOLE["console/ (Static Dispatcher Replay View)"]
        VERIFY["tools/verify/ (Independent MQTT + Log Verifier)"]
        PORT["tools/probe-linux-apis.sh, scripts/ (Fetch, Patch, QSTI, qnx-python-deps)"]
    end

    MGR -->|spawns & supervises| SIL
    MGR <-->|IPC & module vars| MQTT
    EM <-->|energy_flow_request / enforce_limits| ENODE
    ENODE <-->|energy_grid| EVSE
    EVSE <-->|bsp / powermeter| YETI
    YETI <-->|ev_board_support| EV
    AUTH <-->|token / session auth| EVSE

    EVSE -->|ev_info, session_event, powermeter| DRMOD
    DRMOD -->|calls plan| DRLIB
    DRMOD -->|set_external_limits| ENODE

    REFSIM -->|--timeline JSON| CONSOLE
    MQTT -.->|recorded mqtt.jsonl + everest.log| VERIFY
    PORT -.->|patch series in patches/everest/ + ev-cli| QNX
```

## Component Status

| Component | Purpose | Status on Linux | Status on QNX 8.0 |
|---|---|---|---|
| **EVerest `lib/everest/io` + `framework`** | Epoll/eventfd/timerfd event loop, BSD sockets, module process manager | CI builds patched `everest_io` on Ubuntu 24.04; `framework` tests not run on Linux | **Builds and links** (the patch series in `patches/everest/`, `docs/PORTING.md`) |
| **Simulated site (`config/qnx-sil-ac-basic.yaml`)** | `Auth`, `DummyTokenProvider`, `DummyTokenValidator`, `EvseManager`, `EnergyManager`, `EnergyNode`, `YetiSimulator`, `EvManager` + `mosquitto` | Upstream EVerest SIL | **In progress** (no recorded QNX `evidence/` run yet) |
| **`depotready/` planner library** | Exact integer max-flow / min-cost-flow charging planner (C++17) | 14/14 tests pass | **14/14 tests pass, built natively** |
| **`DepotReady` EVerest module** | Reads `ev_info`/`session_event`/`powermeter`, calls `depotready::plan()`, writes `set_external_limits` onto `EnergyNode` (`docs/depotready-design.md`) | **In review (PR #21)** | Pending PR #21 merge and QNX SIL run |
| **`tools/refsim/`** | Independent Python 3 exact-arithmetic reference simulator (`fcfs`, `edf`, `even_split`, `depot_ready`, `oracle`) | 12/12 tests pass | Host-side tool |
| **`console/`** | Static dispatcher view replaying S2-A and S2-B timelines | Verified in Chromium (`1920x1080`) | Host/browser tool |
| **`tools/verify/`** | Independent verifier checking `site_limit`, `charger_limits`, `vehicle_energy`, `log_integrity` (`docs/verifier-spec.md`) | 11/11 tests pass | Host-side verifier for recorded QNX/Linux runs |
