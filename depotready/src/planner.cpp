// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Chandrakant Dubey and contributors

#include "depotready/planner.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <queue>
#include <utility>
#include <vector>

namespace depotready {
namespace {

// 1 Wh, expressed in watt-milliseconds. Flow is computed in W·ms so a slot of
// `max_w` over `duration_ms` is an exact integer, with no rounding inside a
// single plan() call.
constexpr int64_t kWhWms = 3600000;

// Largest amount by which a floored delivered_wh can overstate the remaining
// need. One W·ms below 1 Wh.
constexpr int64_t kDustWms = kWhWms - 1;

constexpr int64_t kInf = std::numeric_limits<int64_t>::max() / 4;

int64_t mul_nonneg(int64_t a, int64_t b) {
    if (a <= 0 || b <= 0) {
        return 0;
    }
    if (a > kInf / b) {
        return kInf;
    }
    return a * b;
}

int64_t remaining_wh(const Vehicle& vehicle) {
    if (vehicle.need_wh <= 0 || vehicle.delivered_wh >= vehicle.need_wh) {
        return 0;
    }
    if (vehicle.delivered_wh < 0) {
        return vehicle.need_wh;
    }
    return vehicle.need_wh - vehicle.delivered_wh;
}

int64_t remaining_wms(const Vehicle& vehicle) {
    return mul_nonneg(remaining_wh(vehicle), kWhWms);
}

int64_t site_limit_at(const std::vector<LimitStep>& limits, int64_t time_ms) {
    bool any = false;
    int64_t best_from = 0;
    int64_t watts = 0;
    for (const LimitStep& step : limits) {
        if (step.from_ms <= time_ms && (!any || step.from_ms >= best_from)) {
            any = true;
            best_from = step.from_ms;
            watts = step.site_w;
        }
    }
    return watts > 0 ? watts : 0;
}

struct Slot {
    int64_t begin_ms = 0;
    int64_t end_ms = 0;
    int64_t site_w = 0;

    int64_t duration_ms() const { return end_ms - begin_ms; }
    int64_t site_cap_wms() const { return mul_nonneg(site_w, duration_ms()); }
};

std::vector<Slot> build_slots(const Input& input) {
    int64_t horizon = input.now_ms;
    for (const Vehicle& vehicle : input.vehicles) {
        if (vehicle.depart_ms > horizon) {
            horizon = vehicle.depart_ms;
        }
    }

    std::vector<int64_t> times;
    times.push_back(input.now_ms);
    auto consider = [&](int64_t time_ms) {
        if (time_ms > input.now_ms && time_ms < horizon) {
            times.push_back(time_ms);
        }
    };
    for (const Vehicle& vehicle : input.vehicles) {
        consider(vehicle.arrive_ms);
        consider(vehicle.depart_ms);
    }
    for (const LimitStep& step : input.limits) {
        consider(step.from_ms);
    }
    if (horizon > input.now_ms) {
        times.push_back(horizon);
    }
    std::sort(times.begin(), times.end());
    times.erase(std::unique(times.begin(), times.end()), times.end());

    std::vector<Slot> slots;
    for (std::size_t i = 0; i + 1 < times.size(); ++i) {
        if (times[i] < input.now_ms || times[i + 1] <= times[i]) {
            continue;
        }
        Slot slot;
        slot.begin_ms = times[i];
        slot.end_ms = times[i + 1];
        slot.site_w = site_limit_at(input.limits, slot.begin_ms);
        slots.push_back(slot);
    }
    return slots;
}

bool plugged_in(const Vehicle& vehicle, int64_t now_ms) {
    return vehicle.arrive_ms <= now_ms && now_ms < vehicle.depart_ms;
}

bool present_in(const Vehicle& vehicle, const Slot& slot) {
    return vehicle.max_w > 0 && vehicle.arrive_ms <= slot.begin_ms && vehicle.depart_ms >= slot.end_ms;
}

bool can_charge(const Vehicle& vehicle, const std::vector<Slot>& slots) {
    if (vehicle.max_w <= 0) {
        return false;
    }
    for (const Slot& slot : slots) {
        if (present_in(vehicle, slot) && slot.site_cap_wms() > 0) {
            return true;
        }
    }
    return false;
}

// --- flow network -----------------------------------------------------------
//
// Dinic's search and the min-cost search each keep one frame per node on the
// path they are walking. On this graph a path is source → vehicle → slot →
// sink, plus residual detours, so the depth stays on the order of the node
// count. Heap traffic is the adjacency lists, the queues, and the result map.

struct Edge {
    int to = 0;
    int rev = 0;
    int64_t cap = 0;
    int64_t cost = 0;
    int64_t initial = 0;
};

class Network {
public:
    explicit Network(int nodes) : graph_(static_cast<std::size_t>(nodes)) {}

    int add_edge(int from, int to, int64_t cap, int64_t cost) {
        Edge forward;
        forward.to = to;
        forward.rev = static_cast<int>(graph_[static_cast<std::size_t>(to)].size());
        forward.cap = cap;
        forward.cost = cost;
        forward.initial = cap;
        Edge backward;
        backward.to = from;
        backward.rev = static_cast<int>(graph_[static_cast<std::size_t>(from)].size());
        backward.cap = 0;
        backward.cost = -cost;
        backward.initial = 0;
        graph_[static_cast<std::size_t>(from)].push_back(forward);
        graph_[static_cast<std::size_t>(to)].push_back(backward);
        return backward.rev;
    }

    int64_t flow_on(int from, int edge_index) const {
        const Edge& edge = graph_[static_cast<std::size_t>(from)][static_cast<std::size_t>(edge_index)];
        return edge.initial - edge.cap;
    }

    int64_t max_flow(int source, int sink) {
        const int nodes = static_cast<int>(graph_.size());
        int64_t total = 0;
        std::vector<int> level(static_cast<std::size_t>(nodes));
        std::vector<int> next_edge(static_cast<std::size_t>(nodes));
        std::vector<int> queue;
        queue.reserve(static_cast<std::size_t>(nodes));

        while (true) {
            std::fill(level.begin(), level.end(), -1);
            level[static_cast<std::size_t>(source)] = 0;
            queue.clear();
            queue.push_back(source);
            for (std::size_t head = 0; head < queue.size(); ++head) {
                const int node = queue[head];
                for (const Edge& edge : graph_[static_cast<std::size_t>(node)]) {
                    if (edge.cap > 0 && level[static_cast<std::size_t>(edge.to)] < 0) {
                        level[static_cast<std::size_t>(edge.to)] = level[static_cast<std::size_t>(node)] + 1;
                        queue.push_back(edge.to);
                    }
                }
            }
            if (level[static_cast<std::size_t>(sink)] < 0) {
                break;
            }
            std::fill(next_edge.begin(), next_edge.end(), 0);
            while (const int64_t pushed = send(source, sink, kInf, level, next_edge)) {
                total += pushed;
            }
        }
        return total;
    }

    // Successive shortest paths with reduced-cost potentials. Edge costs on a
    // fresh graph are non-negative, so the first search is an ordinary Dijkstra.
    int64_t min_cost_flow(int source, int sink, int64_t want) {
        if (want <= 0) {
            return 0;
        }
        const int nodes = static_cast<int>(graph_.size());
        if (potential_.size() != graph_.size()) {
            potential_.assign(graph_.size(), 0);
        }
        int64_t sent = 0;
        std::vector<int64_t> dist(static_cast<std::size_t>(nodes));
        std::vector<int> parent(static_cast<std::size_t>(nodes));
        std::vector<int> parent_edge(static_cast<std::size_t>(nodes));

        while (sent < want) {
            std::fill(dist.begin(), dist.end(), kInf);
            dist[static_cast<std::size_t>(source)] = 0;
            using Item = std::pair<int64_t, int>;
            std::priority_queue<Item, std::vector<Item>, std::greater<Item>> heap;
            heap.push({0, source});
            while (!heap.empty()) {
                const int64_t distance = heap.top().first;
                const int node = heap.top().second;
                heap.pop();
                if (distance != dist[static_cast<std::size_t>(node)]) {
                    continue;
                }
                const auto& edges = graph_[static_cast<std::size_t>(node)];
                for (int index = 0; index < static_cast<int>(edges.size()); ++index) {
                    const Edge& edge = edges[static_cast<std::size_t>(index)];
                    if (edge.cap <= 0) {
                        continue;
                    }
                    const int64_t reduced =
                        edge.cost + potential_[static_cast<std::size_t>(node)] - potential_[static_cast<std::size_t>(edge.to)];
                    const int64_t next = distance + reduced;
                    if (next < dist[static_cast<std::size_t>(edge.to)]) {
                        dist[static_cast<std::size_t>(edge.to)] = next;
                        parent[static_cast<std::size_t>(edge.to)] = node;
                        parent_edge[static_cast<std::size_t>(edge.to)] = index;
                        heap.push({next, edge.to});
                    }
                }
            }
            if (dist[static_cast<std::size_t>(sink)] >= kInf) {
                break;
            }
            for (int node = 0; node < nodes; ++node) {
                if (dist[static_cast<std::size_t>(node)] < kInf) {
                    potential_[static_cast<std::size_t>(node)] += dist[static_cast<std::size_t>(node)];
                }
            }
            int64_t augment = want - sent;
            for (int node = sink; node != source; node = parent[static_cast<std::size_t>(node)]) {
                const int previous = parent[static_cast<std::size_t>(node)];
                const Edge& edge = graph_[static_cast<std::size_t>(previous)][static_cast<std::size_t>(parent_edge[static_cast<std::size_t>(node)])];
                augment = std::min(augment, edge.cap);
            }
            for (int node = sink; node != source; node = parent[static_cast<std::size_t>(node)]) {
                const int previous = parent[static_cast<std::size_t>(node)];
                Edge& edge = graph_[static_cast<std::size_t>(previous)][static_cast<std::size_t>(parent_edge[static_cast<std::size_t>(node)])];
                edge.cap -= augment;
                graph_[static_cast<std::size_t>(node)][static_cast<std::size_t>(edge.rev)].cap += augment;
            }
            sent += augment;
        }
        return sent;
    }

private:
    int64_t send(int node, int sink, int64_t flow, const std::vector<int>& level, std::vector<int>& next_edge) {
        if (node == sink) {
            return flow;
        }
        auto& edges = graph_[static_cast<std::size_t>(node)];
        for (int& index = next_edge[static_cast<std::size_t>(node)]; index < static_cast<int>(edges.size()); ++index) {
            Edge& edge = edges[static_cast<std::size_t>(index)];
            if (edge.cap <= 0 || level[static_cast<std::size_t>(edge.to)] != level[static_cast<std::size_t>(node)] + 1) {
                continue;
            }
            const int64_t pushed = send(edge.to, sink, std::min(flow, edge.cap), level, next_edge);
            if (pushed > 0) {
                edge.cap -= pushed;
                graph_[static_cast<std::size_t>(edge.to)][static_cast<std::size_t>(edge.rev)].cap += pushed;
                return pushed;
            }
        }
        return 0;
    }

    std::vector<std::vector<Edge>> graph_;
    std::vector<int64_t> potential_;
};

struct VehicleSlotEdge {
    int slot = 0;
    int edge = 0;
};

int64_t required_wms(const Vehicle& vehicle) {
    const int64_t remaining = remaining_wms(vehicle);
    if (remaining <= kDustWms) {
        return 0;
    }
    return remaining - kDustWms;
}

// Every chosen vehicle can be given all but < 1 Wh of its reported need.
bool subset_feasible(const std::vector<Vehicle>& vehicles, const std::vector<Slot>& slots, const std::vector<int>& chosen) {
    struct Demand {
        int index = 0;
        int64_t amount = 0;
    };
    std::vector<Demand> demands;
    int64_t total = 0;
    for (const int index : chosen) {
        const int64_t amount = required_wms(vehicles[static_cast<std::size_t>(index)]);
        if (amount > 0) {
            demands.push_back({index, amount});
            total += amount;
        }
    }
    if (total == 0) {
        return true;
    }
    const int vehicle_nodes = static_cast<int>(demands.size());
    const int slot_nodes = static_cast<int>(slots.size());
    Network network(2 + vehicle_nodes + slot_nodes);
    for (int k = 0; k < vehicle_nodes; ++k) {
        network.add_edge(0, 2 + k, demands[static_cast<std::size_t>(k)].amount, 0);
        const Vehicle& vehicle = vehicles[static_cast<std::size_t>(demands[static_cast<std::size_t>(k)].index)];
        for (int s = 0; s < slot_nodes; ++s) {
            const Slot& slot = slots[static_cast<std::size_t>(s)];
            if (!present_in(vehicle, slot) || slot.site_cap_wms() <= 0) {
                continue;
            }
            const int64_t cap = mul_nonneg(vehicle.max_w, slot.duration_ms());
            if (cap > 0) {
                network.add_edge(2 + k, 2 + vehicle_nodes + s, cap, 0);
            }
        }
    }
    for (int s = 0; s < slot_nodes; ++s) {
        const int64_t cap = slots[static_cast<std::size_t>(s)].site_cap_wms();
        if (cap > 0) {
            network.add_edge(2 + vehicle_nodes + s, 1, cap, 0);
        }
    }
    return network.max_flow(0, 1) == total;
}

struct Score {
    int total = 0;
    int pinned = 0;
    std::vector<int64_t> departures;
    std::vector<std::string> ids;
};

bool better_score(const Score& candidate, const Score& incumbent) {
    if (candidate.total != incumbent.total) {
        return candidate.total > incumbent.total;
    }
    if (candidate.pinned != incumbent.pinned) {
        return candidate.pinned > incumbent.pinned;
    }
    if (candidate.departures != incumbent.departures) {
        return candidate.departures < incumbent.departures;
    }
    return candidate.ids < incumbent.ids;
}

Score score_of(const std::vector<Vehicle>& vehicles, const std::vector<int>& chosen) {
    Score score;
    score.total = static_cast<int>(chosen.size());
    score.departures.reserve(chosen.size());
    score.ids.reserve(chosen.size());
    for (const int index : chosen) {
        const Vehicle& vehicle = vehicles[static_cast<std::size_t>(index)];
        if (vehicle.pinned) {
            ++score.pinned;
        }
        score.departures.push_back(vehicle.depart_ms);
        score.ids.push_back(vehicle.id);
    }
    std::sort(score.departures.begin(), score.departures.end());
    std::sort(score.ids.begin(), score.ids.end());
    return score;
}

bool remove_before(const Vehicle& candidate, const Vehicle& incumbent) {
    const int64_t candidate_need = remaining_wms(candidate);
    const int64_t incumbent_need = remaining_wms(incumbent);
    if (candidate_need != incumbent_need) {
        return candidate_need > incumbent_need;
    }
    if (candidate.depart_ms != incumbent.depart_ms) {
        return candidate.depart_ms > incumbent.depart_ms;
    }
    return candidate.id > incumbent.id;
}

std::vector<int> choose_subset(const std::vector<Vehicle>& vehicles, const std::vector<Slot>& slots, const std::vector<int>& candidates) {
    if (candidates.empty()) {
        return {};
    }
    if (subset_feasible(vehicles, slots, candidates)) {
        return candidates;
    }
    if (candidates.size() > 10) {
        std::vector<int> chosen = candidates;
        while (!chosen.empty() && !subset_feasible(vehicles, slots, chosen)) {
            std::vector<int> pool;
            for (const int index : chosen) {
                if (!vehicles[static_cast<std::size_t>(index)].pinned) {
                    pool.push_back(index);
                }
            }
            if (pool.empty()) {
                pool = chosen;
            }
            int victim = pool.front();
            for (const int index : pool) {
                if (remove_before(vehicles[static_cast<std::size_t>(index)], vehicles[static_cast<std::size_t>(victim)])) {
                    victim = index;
                }
            }
            chosen.erase(std::find(chosen.begin(), chosen.end(), victim));
        }
        return chosen;
    }

    Score best = score_of(vehicles, {});
    std::vector<int> best_set;
    const int count = static_cast<int>(candidates.size());
    const int limit = 1 << count;
    std::vector<int> subset;
    subset.reserve(static_cast<std::size_t>(count));
    for (int mask = 0; mask < limit; ++mask) {
        subset.clear();
        for (int bit = 0; bit < count; ++bit) {
            if ((mask & (1 << bit)) != 0) {
                subset.push_back(candidates[static_cast<std::size_t>(bit)]);
            }
        }
        const Score score = score_of(vehicles, subset);
        if (!better_score(score, best)) {
            continue;
        }
        if (!subset_feasible(vehicles, slots, subset)) {
            continue;
        }
        best = score;
        best_set = subset;
    }
    return best_set;
}

struct Allocation {
    std::vector<std::vector<int64_t>> slot_wms;
    std::vector<int64_t> total_wms;
};

Allocation allocate(const std::vector<Vehicle>& vehicles, const std::vector<Slot>& slots, const std::vector<int>& chosen) {
    const int vehicle_count = static_cast<int>(vehicles.size());
    const int slot_count = static_cast<int>(slots.size());
    Allocation allocation;
    allocation.slot_wms.assign(static_cast<std::size_t>(vehicle_count), std::vector<int64_t>(static_cast<std::size_t>(std::max(slot_count, 0)), 0));
    allocation.total_wms.assign(static_cast<std::size_t>(vehicle_count), 0);
    if (slot_count == 0) {
        return allocation;
    }

    struct Demand {
        int index = 0;
        int64_t amount = 0;
    };
    std::vector<Demand> demands;
    for (const int index : chosen) {
        const int64_t remaining = remaining_wms(vehicles[static_cast<std::size_t>(index)]);
        if (remaining <= 0) {
            continue;
        }
        demands.push_back({index, remaining});
    }
    std::vector<int64_t> used(static_cast<std::size_t>(slot_count), 0);
    if (!demands.empty()) {
        const int demand_count = static_cast<int>(demands.size());
        Network network(2 + demand_count + slot_count);
        std::vector<std::vector<VehicleSlotEdge>> slot_edges(static_cast<std::size_t>(demand_count));
        int64_t total = 0;
        for (int k = 0; k < demand_count; ++k) {
            const Demand& demand = demands[static_cast<std::size_t>(k)];
            network.add_edge(0, 2 + k, demand.amount, 0);
            total += demand.amount;
            const Vehicle& vehicle = vehicles[static_cast<std::size_t>(demand.index)];
            for (int s = 0; s < slot_count; ++s) {
                const Slot& slot = slots[static_cast<std::size_t>(s)];
                if (!present_in(vehicle, slot) || slot.site_w <= 0) {
                    continue;
                }
                const int64_t cap = mul_nonneg(vehicle.max_w, slot.duration_ms());
                if (cap <= 0) {
                    continue;
                }
                // Cost is the slot index, so a unit in an earlier slot is cheaper
                // than the same unit later. That is "as early as possible".
                const int edge = network.add_edge(2 + k, 2 + demand_count + s, cap, s);
                slot_edges[static_cast<std::size_t>(k)].push_back({s, edge});
            }
        }
        for (int s = 0; s < slot_count; ++s) {
            const int64_t cap = slots[static_cast<std::size_t>(s)].site_cap_wms();
            if (cap > 0) {
                network.add_edge(2 + demand_count + s, 1, cap, 0);
            }
        }
        network.min_cost_flow(0, 1, total);
        for (int k = 0; k < demand_count; ++k) {
            const int index = demands[static_cast<std::size_t>(k)].index;
            for (const VehicleSlotEdge& link : slot_edges[static_cast<std::size_t>(k)]) {
                const int64_t flow = network.flow_on(2 + k, link.edge);
                if (flow <= 0) {
                    continue;
                }
                allocation.slot_wms[static_cast<std::size_t>(index)][static_cast<std::size_t>(link.slot)] += flow;
                allocation.total_wms[static_cast<std::size_t>(index)] += flow;
                used[static_cast<std::size_t>(link.slot)] += flow;
            }
        }
    }

    std::vector<int64_t> left(static_cast<std::size_t>(slot_count), 0);
    for (int s = 0; s < slot_count; ++s) {
        const int64_t cap = slots[static_cast<std::size_t>(s)].site_cap_wms();
        left[static_cast<std::size_t>(s)] = cap > used[static_cast<std::size_t>(s)] ? cap - used[static_cast<std::size_t>(s)] : 0;
    }

    std::vector<int> dropped;
    std::vector<char> chosen_flag(static_cast<std::size_t>(vehicle_count), 0);
    for (const int index : chosen) {
        chosen_flag[static_cast<std::size_t>(index)] = 1;
    }
    for (int index = 0; index < vehicle_count; ++index) {
        if (chosen_flag[static_cast<std::size_t>(index)] == 0 && remaining_wms(vehicles[static_cast<std::size_t>(index)]) > 0) {
            dropped.push_back(index);
        }
    }
    std::sort(dropped.begin(), dropped.end(), [&](int left_index, int right_index) {
        const Vehicle& a = vehicles[static_cast<std::size_t>(left_index)];
        const Vehicle& b = vehicles[static_cast<std::size_t>(right_index)];
        if (a.depart_ms != b.depart_ms) {
            return a.depart_ms < b.depart_ms;
        }
        return a.id < b.id;
    });
    for (const int index : dropped) {
        const Vehicle& vehicle = vehicles[static_cast<std::size_t>(index)];
        int64_t need = remaining_wms(vehicle) - allocation.total_wms[static_cast<std::size_t>(index)];
        if (need <= 0 || vehicle.max_w <= 0) {
            continue;
        }
        for (int s = 0; s < slot_count && need > 0; ++s) {
            const Slot& slot = slots[static_cast<std::size_t>(s)];
            if (!present_in(vehicle, slot)) {
                continue;
            }
            const int64_t cap = std::min(mul_nonneg(vehicle.max_w, slot.duration_ms()), left[static_cast<std::size_t>(s)]);
            const int64_t take = std::min(cap, need);
            if (take <= 0) {
                continue;
            }
            allocation.slot_wms[static_cast<std::size_t>(index)][static_cast<std::size_t>(s)] += take;
            allocation.total_wms[static_cast<std::size_t>(index)] += take;
            left[static_cast<std::size_t>(s)] -= take;
            need -= take;
        }
    }
    return allocation;
}

int64_t shortfall_wh(int64_t unmet_wms) {
    if (unmet_wms < kWhWms) {
        return 0;
    }
    return (unmet_wms + kWhWms - 1) / kWhWms;
}

bool departs_before(const Vehicle& a, const Vehicle& b) {
    if (a.depart_ms != b.depart_ms) {
        return a.depart_ms < b.depart_ms;
    }
    return a.id < b.id;
}

Output pack_plan(const Input& input, const std::vector<Slot>& slots, const Allocation& allocation) {
    Output output;
    std::vector<int> risk_order;
    for (int index = 0; index < static_cast<int>(input.vehicles.size()); ++index) {
        const Vehicle& vehicle = input.vehicles[static_cast<std::size_t>(index)];
        const int64_t unmet = remaining_wms(vehicle) - allocation.total_wms[static_cast<std::size_t>(index)];
        if (shortfall_wh(unmet) > 0) {
            risk_order.push_back(index);
        }
        if (!plugged_in(vehicle, input.now_ms)) {
            continue;
        }
        int64_t watts = 0;
        if (!slots.empty() && slots.front().duration_ms() > 0) {
            const int64_t flow = allocation.slot_wms[static_cast<std::size_t>(index)][0];
            watts = flow / slots.front().duration_ms();
            if (vehicle.max_w > 0) {
                watts = std::min(watts, vehicle.max_w);
            } else {
                watts = 0;
            }
        }
        output.setpoint_w[vehicle.id] = watts;
    }
    std::sort(risk_order.begin(), risk_order.end(), [&](int a, int b) {
        return departs_before(input.vehicles[static_cast<std::size_t>(a)], input.vehicles[static_cast<std::size_t>(b)]);
    });
    for (const int index : risk_order) {
        const Vehicle& vehicle = input.vehicles[static_cast<std::size_t>(index)];
        const int64_t unmet = remaining_wms(vehicle) - allocation.total_wms[static_cast<std::size_t>(index)];
        output.at_risk.push_back(Risk{vehicle.id, shortfall_wh(unmet)});
    }
    output.all_feasible = output.at_risk.empty();
    return output;
}

int64_t time_to_absorb(int64_t remaining, int64_t power) {
    if (power <= 0 || remaining <= 0) {
        return kInf;
    }
    return (remaining + power - 1) / power;
}

// Forward projection of a maximum-rate greedy rule. delivered_wh is taken as
// exact. A vehicle is at risk when it is still short by at least 1 Wh at its
// departure.
Output project_greedy(const Input& input, bool earliest_departure) {
    Output output;
    const int count = static_cast<int>(input.vehicles.size());
    std::vector<int64_t> still_need(static_cast<std::size_t>(count));
    for (int index = 0; index < count; ++index) {
        still_need[static_cast<std::size_t>(index)] = remaining_wms(input.vehicles[static_cast<std::size_t>(index)]);
    }

    int64_t horizon = input.now_ms;
    std::vector<int64_t> events;
    events.push_back(input.now_ms);
    for (const Vehicle& vehicle : input.vehicles) {
        if (vehicle.depart_ms > horizon) {
            horizon = vehicle.depart_ms;
        }
        if (vehicle.arrive_ms > input.now_ms) {
            events.push_back(vehicle.arrive_ms);
        }
        if (vehicle.depart_ms > input.now_ms) {
            events.push_back(vehicle.depart_ms);
        }
    }
    for (const LimitStep& step : input.limits) {
        if (step.from_ms > input.now_ms && step.from_ms < horizon) {
            events.push_back(step.from_ms);
        }
    }
    std::sort(events.begin(), events.end());
    events.erase(std::unique(events.begin(), events.end()), events.end());

    std::vector<int> order(static_cast<std::size_t>(count));
    for (int index = 0; index < count; ++index) {
        order[static_cast<std::size_t>(index)] = index;
    }
    std::sort(order.begin(), order.end(), [&](int a, int b) {
        const Vehicle& left = input.vehicles[static_cast<std::size_t>(a)];
        const Vehicle& right = input.vehicles[static_cast<std::size_t>(b)];
        const int64_t left_key = earliest_departure ? left.depart_ms : left.arrive_ms;
        const int64_t right_key = earliest_departure ? right.depart_ms : right.arrive_ms;
        if (left_key != right_key) {
            return left_key < right_key;
        }
        return left.id < right.id;
    });

    int64_t time = input.now_ms;
    int guard = 0;
    while (time < horizon && guard < 1000000) {
        ++guard;
        const int64_t site = site_limit_at(input.limits, time);
        int64_t left = site;
        std::vector<int64_t> power(static_cast<std::size_t>(count), 0);
        for (const int index : order) {
            const Vehicle& vehicle = input.vehicles[static_cast<std::size_t>(index)];
            if (!plugged_in(vehicle, time) || still_need[static_cast<std::size_t>(index)] <= 0 || vehicle.max_w <= 0) {
                continue;
            }
            const int64_t grant = std::min(vehicle.max_w, std::max<int64_t>(left, 0));
            power[static_cast<std::size_t>(index)] = grant;
            left -= grant;
        }
        if (time == input.now_ms) {
            for (int index = 0; index < count; ++index) {
                const Vehicle& vehicle = input.vehicles[static_cast<std::size_t>(index)];
                if (plugged_in(vehicle, time)) {
                    output.setpoint_w[vehicle.id] = power[static_cast<std::size_t>(index)];
                }
            }
        }

        int64_t next_event = horizon;
        auto event_it = std::upper_bound(events.begin(), events.end(), time);
        if (event_it != events.end()) {
            next_event = std::min(next_event, *event_it);
        }
        int64_t step = next_event - time;
        if (step <= 0) {
            break;
        }
        for (int index = 0; index < count; ++index) {
            step = std::min(step, time_to_absorb(still_need[static_cast<std::size_t>(index)], power[static_cast<std::size_t>(index)]));
        }
        if (step <= 0) {
            break;
        }
        bool any_power = false;
        for (int index = 0; index < count; ++index) {
            const int64_t watts = power[static_cast<std::size_t>(index)];
            if (watts <= 0) {
                continue;
            }
            any_power = true;
            const int64_t add = std::min(still_need[static_cast<std::size_t>(index)], mul_nonneg(watts, step));
            still_need[static_cast<std::size_t>(index)] -= add;
        }
        time += step;
        if (!any_power) {
            time = next_event;
        }
    }

    std::vector<int> risk_order;
    for (int index = 0; index < count; ++index) {
        if (shortfall_wh(still_need[static_cast<std::size_t>(index)]) > 0) {
            risk_order.push_back(index);
        }
    }
    std::sort(risk_order.begin(), risk_order.end(), [&](int a, int b) {
        return departs_before(input.vehicles[static_cast<std::size_t>(a)], input.vehicles[static_cast<std::size_t>(b)]);
    });
    for (const int index : risk_order) {
        output.at_risk.push_back(Risk{input.vehicles[static_cast<std::size_t>(index)].id, shortfall_wh(still_need[static_cast<std::size_t>(index)])});
    }
    output.all_feasible = output.at_risk.empty();
    return output;
}

}  // namespace

Output plan(const Input& input) {
    const std::vector<Slot> slots = build_slots(input);
    std::vector<int> candidates;
    for (int index = 0; index < static_cast<int>(input.vehicles.size()); ++index) {
        const Vehicle& vehicle = input.vehicles[static_cast<std::size_t>(index)];
        if (required_wms(vehicle) > 0 && can_charge(vehicle, slots)) {
            candidates.push_back(index);
        }
    }
    const std::vector<int> chosen = choose_subset(input.vehicles, slots, candidates);
    const Allocation allocation = allocate(input.vehicles, slots, chosen);
    return pack_plan(input, slots, allocation);
}

Output fcfs(const Input& input) { return project_greedy(input, false); }

Output edf(const Input& input) { return project_greedy(input, true); }

}  // namespace depotready
