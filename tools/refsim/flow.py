# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""Exact integer max-flow and min-cost max-flow solvers for DepotReady & Oracle."""

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass
from fractions import Fraction
from math import gcd
from typing import Sequence


@dataclass(frozen=True)
class FlowSlot:
    """One contiguous time slot [start_ms, end_ms) with constant site limit."""

    start_ms: Fraction
    end_ms: Fraction
    limit_w: int

    @property
    def duration_ms(self) -> Fraction:
        return self.end_ms - self.start_ms

    @property
    def capacity_wms(self) -> Fraction:
        return self.duration_ms * self.limit_w


@dataclass(frozen=True)
class FlowDemand:
    """One vehicle demand for flow scheduling."""

    van_id: str
    plug_in_ms: int
    departure_ms: int
    need_wms: Fraction
    max_power_w: int
    departure_rank: int
    slot0_priority_rank: int = 0


def _lcm(a: int, b: int) -> int:
    return (a * b) // gcd(a, b)


def _scale_to_int(
    slots: Sequence[FlowSlot],
    demands: Sequence[FlowDemand],
) -> tuple[int, list[int], list[int], list[list[int]]]:
    """Scale rational W*ms capacities to exact integers via common denominator."""
    scale = 1
    slot_caps_frac = [s.capacity_wms for s in slots]
    for c in slot_caps_frac:
        scale = _lcm(scale, c.denominator)

    need_fracs = [d.need_wms for d in demands]
    for n in need_fracs:
        scale = _lcm(scale, n.denominator)

    edge_caps_frac: list[list[Fraction]] = []
    for s in slots:
        row: list[Fraction] = []
        for d in demands:
            if d.plug_in_ms <= s.start_ms and s.end_ms <= d.departure_ms:
                cap = s.duration_ms * d.max_power_w
                scale = _lcm(scale, cap.denominator)
                row.append(cap)
            else:
                row.append(Fraction(0))
        edge_caps_frac.append(row)

    slot_caps = [int(c * scale) for c in slot_caps_frac]
    needs = [int(n * scale) for n in need_fracs]
    edge_caps = [[int(c * scale) for c in row] for row in edge_caps_frac]
    return scale, slot_caps, needs, edge_caps


class _Dinic:
    """Dinic max-flow with pure integer capacities."""

    def __init__(self, num_nodes: int) -> None:
        self.n = num_nodes
        self.adj: list[list[list[int]]] = [[] for _ in range(num_nodes)]

    def add_edge(self, u: int, v: int, cap: int) -> None:
        if cap <= 0:
            return
        # [to, rev_idx, cap]
        fwd = [v, len(self.adj[v]), cap]
        rev = [u, len(self.adj[u]), 0]
        self.adj[u].append(fwd)
        self.adj[v].append(rev)

    def max_flow(self, source: int, sink: int) -> int:
        flow = 0
        level = [-1] * self.n

        def bfs() -> bool:
            for i in range(self.n):
                level[i] = -1
            level[source] = 0
            q = deque([source])
            while q:
                u = q.popleft()
                for v, _, cap in self.adj[u]:
                    if cap > 0 and level[v] < 0:
                        level[v] = level[u] + 1
                        if v == sink:
                            return True
                        q.append(v)
            return level[sink] >= 0

        def dfs(u: int, pushed: int, it: list[int]) -> int:
            if pushed == 0 or u == sink:
                return pushed
            adj_u = self.adj[u]
            while it[u] < len(adj_u):
                edge = adj_u[it[u]]
                v, rev, cap = edge
                if cap > 0 and level[v] == level[u] + 1:
                    tr = dfs(v, pushed if pushed < cap else cap, it)
                    if tr > 0:
                        edge[2] -= tr
                        self.adj[v][rev][2] += tr
                        return tr
                it[u] += 1
            return 0

        while bfs():
            it = [0] * self.n
            while True:
                pushed = dfs(source, 1 << 100, it)
                if pushed == 0:
                    break
                flow += pushed
        return flow


class _MinCostMaxFlow:
    """Successive shortest augmenting path min-cost flow using exact integer math."""

    def __init__(self, num_nodes: int) -> None:
        self.n = num_nodes
        # [to, rev_idx, cap, cost]
        self.adj: list[list[list[int]]] = [[] for _ in range(num_nodes)]

    def add_edge(self, u: int, v: int, cap: int, cost: int) -> int:
        if cap <= 0:
            return -1
        idx = len(self.adj[u])
        self.adj[u].append([v, len(self.adj[v]), cap, cost])
        self.adj[v].append([u, idx, 0, -cost])
        return idx

    def solve(self, source: int, sink: int) -> None:
        """Push negative-cost flow from source to sink until no negative-cost path remains."""
        inf = 1 << 120
        pot = [inf] * self.n
        pot[source] = 0

        # Initial potentials via SPFA (handles negative edge costs on initial graph).
        in_q = [False] * self.n
        q = deque([source])
        in_q[source] = True
        while q:
            u = q.popleft()
            in_q[u] = False
            pu = pot[u]
            if pu == inf:
                continue
            for v, _, cap, cost in self.adj[u]:
                if cap > 0 and pu + cost < pot[v]:
                    pot[v] = pu + cost
                    if not in_q[v]:
                        q.append(v)
                        in_q[v] = True

        for i in range(self.n):
            if pot[i] == inf:
                pot[i] = 0

        while True:
            dist = [inf] * self.n
            parent_u = [-1] * self.n
            parent_e = [-1] * self.n
            dist[source] = 0
            heap: list[tuple[int, int]] = [(0, source)]

            while heap:
                d, u = heapq.heappop(heap)
                if d != dist[u]:
                    continue
                pu = pot[u]
                for idx, (v, _, cap, cost) in enumerate(self.adj[u]):
                    if cap > 0:
                        nd = d + cost + pu - pot[v]
                        if nd < dist[v]:
                            dist[v] = nd
                            parent_u[v] = u
                            parent_e[v] = idx
                            heapq.heappush(heap, (nd, v))

            if dist[sink] == inf:
                break

            for i in range(self.n):
                if dist[i] < inf:
                    pot[i] += dist[i]

            # Stop once the cheapest augmenting path is non-negative.
            if pot[sink] - pot[source] >= 0:
                break

            aug = inf
            v = sink
            while v != source:
                u = parent_u[v]
                e = parent_e[v]
                cap = self.adj[u][e][2]
                if cap < aug:
                    aug = cap
                v = u

            v = sink
            while v != source:
                u = parent_u[v]
                e = parent_e[v]
                rev = self.adj[u][e][1]
                self.adj[u][e][2] -= aug
                self.adj[v][rev][2] += aug
                v = u


def _is_subset_feasible(
    slot_caps: list[int],
    needs: list[int],
    edge_caps: list[list[int]],
    indices: Sequence[int],
) -> bool:
    """Return True iff every van in indices can receive its full need."""
    total_need = sum(needs[i] for i in indices)
    if total_need == 0:
        return True

    m = len(slot_caps)
    k = len(indices)
    source = 0
    sink = 1 + m + k
    dinic = _Dinic(sink + 1)

    for s_idx, cap in enumerate(slot_caps):
        if cap > 0:
            dinic.add_edge(source, 1 + s_idx, cap)

    for pos, van_idx in enumerate(indices):
        v_node = 1 + m + pos
        need = needs[van_idx]
        if need > 0:
            dinic.add_edge(v_node, sink, need)
            for s_idx in range(m):
                ec = edge_caps[s_idx][van_idx]
                if ec > 0:
                    dinic.add_edge(1 + s_idx, v_node, ec)

    return dinic.max_flow(source, sink) == total_need


def select_ready_subset(
    slots: Sequence[FlowSlot],
    demands: Sequence[FlowDemand],
) -> list[int]:
    """Return indices (into demands) of the optimal ready subset.

    Assumes `demands` is already sorted in tie-break priority order
    (earliest departure first). Maximizes |R|, breaking ties lexicographically
    by earliest departure.
    """
    if not demands:
        return []

    _, slot_caps, needs, edge_caps = _scale_to_int(slots, demands)
    n = len(demands)
    all_indices = list(range(n))

    if _is_subset_feasible(slot_caps, needs, edge_caps, all_indices):
        return all_indices

    # Filter out individually infeasible demands right away.
    candidates = [
        i
        for i in all_indices
        if sum(edge_caps[s][i] for s in range(len(slot_caps))) >= needs[i]
        and _is_subset_feasible(slot_caps, needs, edge_caps, [i])
    ]

    best: list[int] = []
    m = len(candidates)

    def dfs(pos: int, chosen: list[int]) -> None:
        nonlocal best
        if len(chosen) > len(best):
            best = list(chosen)
        if pos == m:
            return
        if len(chosen) + (m - pos) <= len(best):
            return

        cand = candidates[pos]
        chosen.append(cand)
        if _is_subset_feasible(slot_caps, needs, edge_caps, chosen):
            dfs(pos + 1, chosen)
        chosen.pop()

        if len(chosen) + (m - pos - 1) > len(best):
            dfs(pos + 1, chosen)

    dfs(0, [])
    return best


def solve_min_cost_schedule(
    slots: Sequence[FlowSlot],
    demands: Sequence[FlowDemand],
    ready_indices: Sequence[int],
    *,
    prioritize_slot0_edf: bool = True,
) -> list[list[Fraction]]:
    """Compute exact energy allocation matrix allocation[slot_idx][van_idx] in W*ms.

    - Ready vans receive full need first (dominant negative cost).
    - Non-ready vans receive leftover energy in departure_rank order.
    - Energy is delivered as early as possible (cost increases with slot index).
    - Within slot 0, if prioritize_slot0_edf is True, earliest departures are
      preferred so slack is maximized for urgent vehicles.
    """
    m = len(slots)
    n = len(demands)
    if m == 0 or n == 0:
        return [[Fraction(0) for _ in range(n)] for _ in range(m)]

    scale, slot_caps, needs, edge_caps = _scale_to_int(slots, demands)
    ready_set = set(ready_indices)

    source = 0
    sink = 1 + m + n
    mcmf = _MinCostMaxFlow(sink + 1)

    # Cost hierarchy (strictly separated magnitudes across tiers):
    # Tier 1: ready van -> sink: -10^12
    # Tier 2: dropped van -> sink (ordered by departure_rank): -10^9 + 10^5 * rank
    # Tier 3: source -> slot s: 1000 * s  (max s << 10^5 so tier 2 > tier 3)
    # Tier 4: slot 0 -> van i: departure_rank (<< 1000 so slot 0 < slot 1)
    ready_reward = -1_000_000_000_000
    leftover_base_reward = -1_000_000_000
    leftover_rank_penalty = 100_000
    slot_cost_step = 1_000

    # Order dropped vans consecutively by their departure rank.
    dropped_order = sorted(
        (i for i in range(n) if i not in ready_set),
        key=lambda i: demands[i].departure_rank,
    )
    dropped_rank = {i: rank for rank, i in enumerate(dropped_order)}

    for s_idx, cap in enumerate(slot_caps):
        if cap > 0:
            mcmf.add_edge(source, 1 + s_idx, cap, slot_cost_step * s_idx)

    # Track slot -> van edge indices to recover exact flow values.
    edge_refs: list[list[int]] = [[-1] * n for _ in range(m)]
    for s_idx in range(m):
        for v_idx in range(n):
            ec = edge_caps[s_idx][v_idx]
            if ec > 0:
                if s_idx == 0 and prioritize_slot0_edf:
                    intra_cost = (
                        demands[v_idx].slot0_priority_rank
                        if v_idx in ready_set
                        else n + dropped_rank[v_idx]
                    )
                else:
                    intra_cost = 0
                edge_refs[s_idx][v_idx] = mcmf.add_edge(1 + s_idx, 1 + m + v_idx, ec, intra_cost)

    for v_idx in range(n):
        need = needs[v_idx]
        if need <= 0:
            continue
        if v_idx in ready_set:
            cost = ready_reward
        else:
            cost = leftover_base_reward + leftover_rank_penalty * dropped_rank[v_idx]
        mcmf.add_edge(1 + m + v_idx, sink, need, cost)

    mcmf.solve(source, sink)

    result: list[list[Fraction]] = []
    for s_idx in range(m):
        row: list[Fraction] = []
        for v_idx in range(n):
            e_idx = edge_refs[s_idx][v_idx]
            if e_idx < 0:
                row.append(Fraction(0))
            else:
                orig_cap = edge_caps[s_idx][v_idx]
                rem_cap = mcmf.adj[1 + s_idx][e_idx][2]
                used = orig_cap - rem_cap
                row.append(Fraction(used, scale))
        result.append(row)
    return result
