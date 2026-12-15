# DepotReady planner

Standalone C++17 library that decides how much power each plugged-in vehicle
gets so that as many as possible leave with the energy they need. It has no
EVerest dependency. A later change can wrap `plan` as an energy-management
strategy.

## Build

Requires a C++17 compiler, CMake, Ninja and GoogleTest. If GoogleTest is not
installed, CMake downloads it.

```bash
cmake -S depotready -B build/depotready -G Ninja
cmake --build build/depotready
ctest --test-dir build/depotready
```

Build with both `g++` and `clang++` (`-Wall -Wextra -Wpedantic -Werror` is on
for this target). The decision logic uses no floating point.

## Units

| Quantity | Unit | Type |
|---|---|---|
| Power | watts | `int64_t` |
| Energy | watt-hours | `int64_t` |
| Time | milliseconds since an arbitrary origin | `int64_t` |

Inside one call, energy is accounted in watt-milliseconds (`Wh * 3_600_000`)
so a slot's capacity is `power_w * duration_ms` with no rounding. Setpoints
are integer watts: the first slot's energy divided by its length.

A gap below 1 Wh is not a shortfall. `delivered_wh` is an integer, and a
caller that floors a meter reading overstates the remaining need by less than
1 Wh. Dropping a vehicle over that gap would throw away a feasible departure
on the next call. Identifiers should be unique.

## API

```cpp
depotready::Output depotready::plan(const depotready::Input&);
depotready::Output depotready::fcfs(const depotready::Input&);  // first plugged in
depotready::Output depotready::edf(const depotready::Input&);   // earliest departure
```

`LimitStep` is piecewise constant. The step with the latest `from_ms` that is
still `<= t` is the limit at `t`; the last step holds forever. Two steps with
the same `from_ms` use the later entry. Before the first step the limit is 0 W.

`setpoint_w` contains every vehicle plugged in at `now_ms`
(`arrive_ms <= now_ms < depart_ms`), including zeros. `at_risk` lists vehicles
that miss their energy by at least 1 Wh, earliest departure first.
`all_feasible` is true when `at_risk` is empty.

`fcfs` and `edf` assign the current site limit, in order, at each vehicle's
maximum rate. Their `at_risk` list is a forward projection of that same rule
with `delivered_wh` taken as exact. `plan` is the one that looks ahead.

## Algorithm

Time is cut into slots at every arrival, departure and limit change after
`now_ms`. A slot's site cap and a vehicle's cap are constant inside it.

A set of vehicles is feasible when each of them can be given all but less than
1 Wh of its reported remaining energy. The network is

```
source → vehicle (remaining need) → slot (max_w × length, only while present) → sink (site limit × length)
```

Feasibility is a maximum flow (Dinic). Up to 10 vehicles that can still charge,
the served set is the exact maximum: largest count, then more pinned vehicles,
then the lexicographically earliest departure times, then id. Above 10, the
vehicle with the largest remaining need is removed until the rest fit.
Unpinned vehicles are removed before pinned ones. Ties remove the later
departure, then the greater id.

The served vehicles are then scheduled as early as possible: one minimum-cost
flow of each vehicle's full remaining energy, with cost equal to the slot
index. Vehicles left out of the set receive whatever site capacity remains,
earliest departure first, and again as early as possible. A vehicle that can
still finish is not delayed so that a dropped vehicle can charge sooner.

On S2-B that residual is 600 Wh for E2, so `at_risk` is 10400 Wh. `tools/refsim`
reports 9083 Wh for the same day: its joint schedule defers vehicles that can
charge later and gives E2 the power they would have taken early. `plan` does
not. Callers publish `plan`'s shortfall.

The first slot's flows, divided by the slot length, are the setpoints. No
setpoint exceeds the vehicle's `max_w` or is given to a vehicle that is not
plugged in, and the sum does not exceed the site limit active at `now_ms`.

## Memory

`plan`, `fcfs` and `edf` do not keep memory between calls. Each call allocates:

- a vector of slot boundaries
- Dinic and minimum-cost-flow adjacency lists (one node per served vehicle,
  one per slot, plus source and sink), rebuilt for every feasibility check
- Dijkstra and breadth-first queues, distance arrays and parent arrays
- the result `std::map` (one node per plugged-in vehicle) and the `at_risk`
  vector

The flow search is recursive, one frame per node on the path it is walking.
On this graph that depth stays on the order of the node count. A controller
thread with a very small stack should call `plan` from a thread whose stack is
a few hundred kilobytes, or from the main thread. This library is built and
tested on Linux; a QNX build of the same CMake target is still to be done.
