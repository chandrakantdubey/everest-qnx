// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Chandrakant Dubey and contributors

#pragma once

#include <cstdint>
#include <map>
#include <string>
#include <vector>

// Departure-aware charging planner.
//
// Units are integers: power in watts, energy in watt-hours, time in
// milliseconds. The decision logic does not use floating point.
//
// A gap smaller than 1 Wh is not reported as a shortfall. delivered_wh is an
// integer, so a caller that floors an exact meter reading overstates the
// remaining need by less than 1 Wh. Treating that gap as met keeps a tight
// but feasible departure from being dropped on the next call.

namespace depotready {

struct Vehicle {
    std::string id;
    int64_t arrive_ms = 0;
    int64_t depart_ms = 0;
    int64_t need_wh = 0;
    int64_t delivered_wh = 0;
    int64_t max_w = 0;
    bool pinned = false;
};

// Piecewise-constant site limit. The step with the latest from_ms that is
// still <= t is active at time t. The last step holds forever. If two steps
// share a from_ms, the later one in this vector wins. Before the first step
// the limit is 0 W.
struct LimitStep {
    int64_t from_ms = 0;
    int64_t site_w = 0;
};

struct Input {
    int64_t now_ms = 0;
    std::vector<LimitStep> limits;
    std::vector<Vehicle> vehicles;
};

struct Risk {
    std::string id;
    int64_t shortfall_wh = 0;
};

struct Output {
    // Power for each vehicle that is plugged in at now_ms (arrive <= now <
    // depart), including zeros. Identifiers should be unique; a duplicate id
    // keeps the last vehicle's setpoint.
    std::map<std::string, int64_t> setpoint_w;
    // Vehicles that will miss their energy by at least 1 Wh, earliest
    // departure first.
    std::vector<Risk> at_risk;
    bool all_feasible = false;
};

// Feasible: deliver every vehicle's energy as early as possible.
// Infeasible: keep the largest set that can still leave full (pinned wins a
// tie, then earliest departure, then id). Exact search up to 10 vehicles
// that can still charge; beyond that, drop the largest remaining need first
// (unpinned before pinned). Leftover power goes to the others in departure
// order.
Output plan(const Input& input);

// Greedy baselines at maximum rate for vehicles plugged in now.
// First plugged in, first served. at_risk is a forward projection of this
// same rule, treating delivered_wh as exact.
Output fcfs(const Input& input);

// Earliest departure first. Same projection as fcfs.
Output edf(const Input& input);

}  // namespace depotready
