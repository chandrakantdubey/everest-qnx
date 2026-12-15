// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Chandrakant Dubey and contributors

#include "depotready/planner.hpp"

#include <gtest/gtest.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <map>
#include <random>
#include <string>
#include <vector>

namespace {

constexpr int64_t kWhWms = 3600000;

constexpr int64_t at(int hour, int minute) {
    return (static_cast<int64_t>(hour) * 3600 + minute * 60) * 1000;
}

depotready::Vehicle van(std::string id, int64_t arrive, int64_t depart, int64_t max_w, int64_t need_wh = 11000) {
    depotready::Vehicle vehicle;
    vehicle.id = std::move(id);
    vehicle.arrive_ms = arrive;
    vehicle.depart_ms = depart;
    vehicle.need_wh = need_wh;
    vehicle.delivered_wh = 0;
    vehicle.max_w = max_w;
    vehicle.pinned = false;
    return vehicle;
}

int64_t site_at(const std::vector<depotready::LimitStep>& limits, int64_t time_ms) {
    bool any = false;
    int64_t best = 0;
    int64_t watts = 0;
    for (const auto& step : limits) {
        if (step.from_ms <= time_ms && (!any || step.from_ms >= best)) {
            any = true;
            best = step.from_ms;
            watts = step.site_w;
        }
    }
    return std::max<int64_t>(watts, 0);
}

int64_t first_slot_ms(const depotready::Input& input) {
    int64_t horizon = input.now_ms;
    for (const auto& vehicle : input.vehicles) {
        horizon = std::max(horizon, vehicle.depart_ms);
    }
    int64_t next = horizon;
    auto consider = [&](int64_t time_ms) {
        if (time_ms > input.now_ms && time_ms < next) {
            next = time_ms;
        }
    };
    for (const auto& vehicle : input.vehicles) {
        consider(vehicle.arrive_ms);
        consider(vehicle.depart_ms);
    }
    for (const auto& step : input.limits) {
        consider(step.from_ms);
    }
    if (next <= input.now_ms) {
        return 0;
    }
    return next - input.now_ms;
}

void expect_setpoints_respect_limits(const depotready::Input& input, const depotready::Output& output) {
    int64_t total = 0;
    for (const auto& entry : output.setpoint_w) {
        EXPECT_GE(entry.second, 0) << entry.first;
        total += entry.second;
        const depotready::Vehicle* vehicle = nullptr;
        for (const auto& candidate : input.vehicles) {
            if (candidate.id == entry.first) {
                vehicle = &candidate;
                break;
            }
        }
        if (vehicle == nullptr) {
            ADD_FAILURE() << entry.first;
            continue;
        }
        EXPECT_LE(vehicle->arrive_ms, input.now_ms) << entry.first;
        EXPECT_LT(input.now_ms, vehicle->depart_ms) << entry.first;
        EXPECT_LE(entry.second, std::max<int64_t>(vehicle->max_w, 0)) << entry.first;
        if (vehicle->delivered_wh >= vehicle->need_wh) {
            EXPECT_EQ(entry.second, 0) << entry.first;
        }
    }
    EXPECT_LE(total, site_at(input.limits, input.now_ms));
}

enum class Policy { Plan, Fcfs, Edf };

depotready::Output run_policy(Policy policy, const depotready::Input& input) {
    switch (policy) {
    case Policy::Plan:
        return depotready::plan(input);
    case Policy::Fcfs:
        return depotready::fcfs(input);
    case Policy::Edf:
        return depotready::edf(input);
    }
    return {};
}

struct SimResult {
    int ready = 0;
    std::map<std::string, int64_t> short_wh;
};

SimResult simulate(Policy policy, std::vector<depotready::Vehicle> vehicles, std::vector<depotready::LimitStep> limits) {
    const int64_t start = [&] {
        int64_t value = vehicles.front().arrive_ms;
        for (const auto& vehicle : vehicles) {
            value = std::min(value, vehicle.arrive_ms);
        }
        return value;
    }();
    const int64_t end = [&] {
        int64_t value = start;
        for (const auto& vehicle : vehicles) {
            value = std::max(value, vehicle.depart_ms);
        }
        return value;
    }();

    std::map<std::string, int64_t> delivered_wms;
    std::map<std::string, int64_t> need_wms;
    for (const auto& vehicle : vehicles) {
        delivered_wms[vehicle.id] = 0;
        need_wms[vehicle.id] = vehicle.need_wh * kWhWms;
    }

    for (int64_t time = start; time < end; time += 60000) {
        depotready::Input input;
        input.now_ms = time;
        input.limits.assign(limits.begin(), limits.end());
        for (const auto& prototype : vehicles) {
            depotready::Vehicle vehicle = prototype;
            vehicle.delivered_wh = delivered_wms[vehicle.id] / kWhWms;
            input.vehicles.push_back(vehicle);
        }
        const depotready::Output output = run_policy(policy, input);
        expect_setpoints_respect_limits(input, output);
        for (const auto& vehicle : vehicles) {
            if (!(vehicle.arrive_ms <= time && time < vehicle.depart_ms)) {
                EXPECT_EQ(output.setpoint_w.count(vehicle.id), 0u) << vehicle.id << " at " << time;
                continue;
            }
            const auto found = output.setpoint_w.find(vehicle.id);
            const int64_t watts = found == output.setpoint_w.end() ? 0 : found->second;
            int64_t add = watts * 60000;
            const int64_t remaining = need_wms[vehicle.id] - delivered_wms[vehicle.id];
            if (add > remaining) {
                add = remaining;
            }
            if (add < 0) {
                add = 0;
            }
            delivered_wms[vehicle.id] += add;
        }
    }

    SimResult result;
    for (const auto& vehicle : vehicles) {
        const int64_t unmet = need_wms[vehicle.id] - delivered_wms[vehicle.id];
        if (unmet <= 0) {
            ++result.ready;
        } else {
            result.short_wh[vehicle.id] = unmet / kWhWms;
        }
    }
    return result;
}

std::vector<depotready::LimitStep> depot_limits(int64_t dip_w) {
    return {{0, 44000}, {at(5, 30), dip_w}, {at(6, 30), 44000}};
}

std::vector<depotready::Vehicle> scenario_s1() {
    return {
        van("V1", at(4, 45), at(7, 30), 11000),
        van("V2", at(4, 45), at(7, 45), 11000),
        van("V3", at(4, 45), at(8, 0), 11000),
        van("V4", at(4, 45), at(8, 30), 11000),
        van("E1", at(5, 30), at(6, 30), 11000),
        van("E2", at(5, 30), at(6, 30), 11000),
    };
}

std::vector<depotready::Vehicle> scenario_s2() {
    return {
        van("V1", at(4, 0), at(7, 30), 11000),
        van("V2", at(4, 45), at(7, 45), 11000),
        van("V3", at(4, 45), at(8, 0), 11000),
        van("V4", at(4, 45), at(7, 0), 7400),
        van("E1", at(5, 20), at(6, 30), 11000),
        van("E2", at(5, 20), at(6, 30), 11000),
    };
}

void expect_ready(const char* label, Policy policy, const std::vector<depotready::Vehicle>& vehicles,
                   const std::vector<depotready::LimitStep>& limits, int ready) {
    const SimResult result = simulate(policy, vehicles, limits);
    EXPECT_EQ(result.ready, ready) << label;
    if (result.ready != ready) {
        for (const auto& entry : result.short_wh) {
            std::cerr << label << " short " << entry.first << " " << entry.second << " Wh\n";
        }
    }
}

}  // namespace

TEST(Planner, EmptyInputIsFeasible) {
    const depotready::Output output = depotready::plan({});
    EXPECT_TRUE(output.all_feasible);
    EXPECT_TRUE(output.setpoint_w.empty());
    EXPECT_TRUE(output.at_risk.empty());
}

TEST(Planner, OneVehicleChargesAtTheRateThatMeetsItsNeed) {
    depotready::Input input;
    input.now_ms = 0;
    input.limits = {{0, 44000}};
    input.vehicles = {van("A", 0, at(1, 0), 11000, 1000)};
    const depotready::Output output = depotready::plan(input);
    EXPECT_TRUE(output.all_feasible);
    ASSERT_EQ(output.setpoint_w.at("A"), 1000);
}

TEST(Planner, LimitOfZeroServesNobody) {
    depotready::Input input;
    input.now_ms = 0;
    input.limits = {{0, 0}};
    input.vehicles = {van("A", 0, at(2, 0), 11000, 5000)};
    const depotready::Output output = depotready::plan(input);
    EXPECT_FALSE(output.all_feasible);
    EXPECT_EQ(output.setpoint_w.at("A"), 0);
    ASSERT_EQ(output.at_risk.size(), 1u);
    EXPECT_EQ(output.at_risk[0].id, "A");
    EXPECT_EQ(output.at_risk[0].shortfall_wh, 5000);
}

TEST(Planner, VehicleThatArrivesLaterHasNoSetpoint) {
    depotready::Input input;
    input.now_ms = 0;
    input.limits = {{0, 20000}};
    input.vehicles = {van("A", at(1, 0), at(2, 0), 11000, 11000)};
    const depotready::Output output = depotready::plan(input);
    EXPECT_TRUE(output.all_feasible) << "an hour at 11 kW covers 11 kWh";
    EXPECT_TRUE(output.setpoint_w.empty());
    EXPECT_TRUE(output.at_risk.empty());
}

TEST(Planner, DepartureAlreadyPassedIsAShortfall) {
    depotready::Input input;
    input.now_ms = at(1, 0);
    input.limits = {{0, 44000}};
    input.vehicles = {van("A", 0, at(0, 30), 11000, 4000)};
    input.vehicles[0].delivered_wh = 1000;
    const depotready::Output output = depotready::plan(input);
    EXPECT_FALSE(output.all_feasible);
    EXPECT_TRUE(output.setpoint_w.empty());
    ASSERT_EQ(output.at_risk.size(), 1u);
    EXPECT_EQ(output.at_risk[0].id, "A");
    EXPECT_EQ(output.at_risk[0].shortfall_wh, 3000);
}

TEST(Planner, TwoLimitSteps) {
    depotready::Input early;
    early.now_ms = 0;
    early.limits = {{0, 0}, {at(1, 0), 5000}};
    early.vehicles = {van("A", 0, at(2, 0), 10000, 5000)};
    const depotready::Output before = depotready::plan(early);
    EXPECT_TRUE(before.all_feasible);
    EXPECT_EQ(before.setpoint_w.at("A"), 0);

    depotready::Input later = early;
    later.now_ms = at(1, 0);
    const depotready::Output during = depotready::plan(later);
    EXPECT_TRUE(during.all_feasible);
    EXPECT_EQ(during.setpoint_w.at("A"), 5000);
}

TEST(Planner, FcfsGivesPowerToTheEarliestArrival) {
    depotready::Input input;
    input.now_ms = 0;
    input.limits = {{0, 1000}};
    input.vehicles = {
        van("late", at(0, 10), at(2, 0), 1000, 1000),
        van("early", 0, at(3, 0), 1000, 1000),
        van("middle", at(0, 5), at(2, 0), 1000, 1000),
    };
    const depotready::Output output = depotready::fcfs(input);
    EXPECT_EQ(output.setpoint_w.at("early"), 1000);
    EXPECT_EQ(output.setpoint_w.count("late"), 0u);
    EXPECT_EQ(output.setpoint_w.count("middle"), 0u);
}

TEST(Planner, EdfGivesPowerToTheEarliestDeparture) {
    depotready::Input input;
    input.now_ms = 0;
    input.limits = {{0, 1000}};
    input.vehicles = {
        van("soon", 0, at(1, 0), 1000, 1000),
        van("later", 0, at(3, 0), 1000, 1000),
    };
    const depotready::Output output = depotready::edf(input);
    EXPECT_EQ(output.setpoint_w.at("soon"), 1000);
    EXPECT_EQ(output.setpoint_w.at("later"), 0);
}

TEST(Planner, PinnedWinsATieButNotALargerSet) {
    depotready::Input tie;
    tie.now_ms = 0;
    tie.limits = {{0, 11000}};
    tie.vehicles = {van("A", 0, at(1, 0), 11000, 11000), van("B", 0, at(1, 0), 11000, 11000)};
    tie.vehicles[1].pinned = true;
    const depotready::Output pinned = depotready::plan(tie);
    EXPECT_FALSE(pinned.all_feasible);
    ASSERT_EQ(pinned.at_risk.size(), 1u);
    EXPECT_EQ(pinned.at_risk[0].id, "A");
    EXPECT_EQ(pinned.setpoint_w.at("B"), 11000);
    EXPECT_EQ(pinned.setpoint_w.at("A"), 0);

    // The pinned vehicle cannot finish. Two smaller unpinned vehicles can.
    // Cardinality comes first, so both unpinned vehicles are served.
    depotready::Input larger;
    larger.now_ms = 0;
    larger.limits = {{0, 11000}};
    larger.vehicles = {
        van("big", 0, at(1, 0), 11000, 11000),
        van("u1", 0, at(1, 0), 5500, 5500),
        van("u2", 0, at(1, 0), 5500, 5500),
    };
    larger.vehicles[0].pinned = true;
    const depotready::Output output = depotready::plan(larger);
    EXPECT_FALSE(output.all_feasible);
    ASSERT_EQ(output.at_risk.size(), 1u);
    EXPECT_EQ(output.at_risk[0].id, "big");
}

TEST(Planner, PlannedEnergyDoesNotExceedNeed) {
    depotready::Input input;
    input.now_ms = at(4, 0);
    input.limits = {{0, 44000}, {at(5, 0), 10000}, {at(6, 0), 44000}};
    input.vehicles = {
        van("A", at(4, 0), at(7, 0), 11000, 3000),
        van("B", at(4, 30), at(8, 0), 7400, 8000),
    };
    input.vehicles[0].delivered_wh = 500;
    const depotready::Output output = depotready::plan(input);
    expect_setpoints_respect_limits(input, output);
    const int64_t slot = first_slot_ms(input);
    ASSERT_GT(slot, 0);
    for (const auto& vehicle : input.vehicles) {
        const auto found = output.setpoint_w.find(vehicle.id);
        if (found == output.setpoint_w.end()) {
            continue;
        }
        const int64_t remaining_wh = std::max<int64_t>(vehicle.need_wh - vehicle.delivered_wh, 0);
        EXPECT_LE(found->second, (remaining_wh * kWhWms) / slot) << vehicle.id;
    }
}

TEST(Scenarios, SixVanTable) {
    const std::vector<depotready::Vehicle> s1 = scenario_s1();
    const std::vector<depotready::Vehicle> s2 = scenario_s2();

    expect_ready("S1 X=22 fcfs", Policy::Fcfs, s1, depot_limits(22000), 4);
    expect_ready("S1 X=22 edf", Policy::Edf, s1, depot_limits(22000), 6);
    expect_ready("S1 X=22 plan", Policy::Plan, s1, depot_limits(22000), 6);

    expect_ready("S1 X=11 fcfs", Policy::Fcfs, s1, depot_limits(11000), 4);
    expect_ready("S1 X=11 edf", Policy::Edf, s1, depot_limits(11000), 5);
    expect_ready("S1 X=11 plan", Policy::Plan, s1, depot_limits(11000), 5);

    expect_ready("S2 X=22 fcfs", Policy::Fcfs, s2, depot_limits(22000), 4);
    expect_ready("S2 X=22 edf", Policy::Edf, s2, depot_limits(22000), 5);
    expect_ready("S2 X=22 plan", Policy::Plan, s2, depot_limits(22000), 6);

    expect_ready("S2 X=11 fcfs", Policy::Fcfs, s2, depot_limits(11000), 4);
    expect_ready("S2 X=11 edf", Policy::Edf, s2, depot_limits(11000), 4);
    expect_ready("S2 X=11 plan", Policy::Plan, s2, depot_limits(11000), 5);

    const SimResult s1_tight = simulate(Policy::Plan, s1, depot_limits(11000));
    ASSERT_EQ(s1_tight.short_wh.size(), 1u);
    ASSERT_TRUE(s1_tight.short_wh.count("E2"));
    EXPECT_NEAR(static_cast<double>(s1_tight.short_wh.at("E2")), 11000.0, 2.0);
    std::cout << "S1 X=11 plan E2 short " << s1_tight.short_wh.at("E2") << " Wh\n";

    const SimResult s2_tight = simulate(Policy::Plan, s2, depot_limits(11000));
    ASSERT_EQ(s2_tight.short_wh.size(), 1u);
    ASSERT_TRUE(s2_tight.short_wh.count("E2"));
    // Residual after packing the feasible set early. Not the refsim figure.
    EXPECT_EQ(s2_tight.short_wh.at("E2"), 10400);
}

// S2-B at 05:20, after 35 minutes at full rate. The feasible set is V2, V3,
// V4 and E1. They take the 44 kW slot first (11000 + 11000 + 7400 + 11000),
// and E2 is left the residual 3600 W. Over the 10 minutes before the dip that
// is 600 Wh, and the dip itself is filled by the feasible set, so at_risk
// stays 10400 Wh. tools/refsim reports 9083 Wh because its joint schedule
// defers vehicles that can wait and gives E2 that early power instead.
TEST(Scenarios, S2BShortfallIsResidualAfterEarlyPacking) {
    depotready::Input input;
    input.now_ms = at(5, 20);
    input.limits = depot_limits(11000);
    input.vehicles = scenario_s2();
    input.vehicles[0].delivered_wh = 11000;
    input.vehicles[1].delivered_wh = 6416;
    input.vehicles[2].delivered_wh = 6416;
    input.vehicles[3].delivered_wh = 4316;

    const depotready::Output output = depotready::plan(input);
    EXPECT_EQ(output.setpoint_w.at("E1"), 11000);
    EXPECT_EQ(output.setpoint_w.at("V2"), 11000);
    EXPECT_EQ(output.setpoint_w.at("V3"), 11000);
    EXPECT_EQ(output.setpoint_w.at("V4"), 7400);
    EXPECT_EQ(output.setpoint_w.at("E2"), 3600);
    ASSERT_EQ(output.at_risk.size(), 1u);
    EXPECT_EQ(output.at_risk[0].id, "E2");
    EXPECT_EQ(output.at_risk[0].shortfall_wh, 10400);
}

TEST(Properties, SeededRandomInvariants) {
    std::mt19937 rng(20261215);
    std::uniform_int_distribution<int> count_dist(1, 6);
    std::uniform_int_distribution<int> bool_dist(0, 1);
    std::uniform_int_distribution<int64_t> minute_dist(0, 8 * 60);
    std::uniform_int_distribution<int64_t> span_dist(30, 240);
    std::uniform_int_distribution<int64_t> need_dist(0, 20000);
    std::uniform_int_distribution<int64_t> power_dist(0, 22000);
    std::uniform_int_distribution<int64_t> site_dist(0, 80000);

    constexpr int kCases = 1000;
    for (int case_index = 0; case_index < kCases; ++case_index) {
        depotready::Input input;
        const int count = count_dist(rng);
        const int64_t origin = minute_dist(rng) * 60000;
        input.now_ms = origin;
        input.limits.push_back({0, site_dist(rng)});
        if (bool_dist(rng) == 1) {
            input.limits.push_back({origin + span_dist(rng) * 60000, site_dist(rng)});
        }
        for (int index = 0; index < count; ++index) {
            const int64_t arrive = origin + minute_dist(rng) * 60000;
            depotready::Vehicle vehicle = van("v" + std::to_string(index), arrive, arrive + span_dist(rng) * 60000, power_dist(rng), need_dist(rng));
            if (vehicle.need_wh > 0) {
                std::uniform_int_distribution<int64_t> delivered_dist(0, vehicle.need_wh);
                vehicle.delivered_wh = delivered_dist(rng);
            }
            vehicle.pinned = bool_dist(rng) == 1;
            // A vehicle already here keeps the property meaningful at now_ms.
            if (index == 0) {
                vehicle.arrive_ms = std::min(vehicle.arrive_ms, input.now_ms);
                if (vehicle.depart_ms <= input.now_ms) {
                    vehicle.depart_ms = input.now_ms + 60000;
                }
            }
            input.vehicles.push_back(vehicle);
        }

        const depotready::Output planned = depotready::plan(input);
        const depotready::Output earliest = depotready::edf(input);
        const depotready::Output first = depotready::fcfs(input);
        expect_setpoints_respect_limits(input, planned);
        expect_setpoints_respect_limits(input, earliest);
        expect_setpoints_respect_limits(input, first);

        const int64_t slot = first_slot_ms(input);
        if (slot > 0) {
            for (const auto& vehicle : input.vehicles) {
                const auto found = planned.setpoint_w.find(vehicle.id);
                if (found == planned.setpoint_w.end()) {
                    continue;
                }
                const int64_t remaining_wh = std::max<int64_t>(vehicle.need_wh - vehicle.delivered_wh, 0);
                EXPECT_LE(found->second, (remaining_wh * kWhWms) / slot) << "case " << case_index << " vehicle " << vehicle.id;
            }
        }

        const int plan_served = count - static_cast<int>(planned.at_risk.size());
        const int edf_served = count - static_cast<int>(earliest.at_risk.size());
        EXPECT_GE(plan_served, edf_served) << "case " << case_index;
    }
}

TEST(Properties, GreedyRemovalStillRespectsLimits) {
    std::mt19937 rng(20261215);
    std::uniform_int_distribution<int64_t> site_dist(1000, 50000);
    std::uniform_int_distribution<int64_t> power_dist(1000, 11000);
    std::uniform_int_distribution<int64_t> need_dist(1000, 15000);
    for (int case_index = 0; case_index < 20; ++case_index) {
        depotready::Input input;
        input.now_ms = 0;
        input.limits = {{0, site_dist(rng)}};
        for (int index = 0; index < 12; ++index) {
            const int64_t arrive = index * 60000;
            depotready::Vehicle vehicle = van("g" + std::to_string(index), arrive, arrive + at(2, 0), power_dist(rng), need_dist(rng));
            vehicle.pinned = index == 0;
            input.vehicles.push_back(vehicle);
        }
        const depotready::Output output = depotready::plan(input);
        expect_setpoints_respect_limits(input, output);
    }
}

TEST(Performance, ReportPlanTime) {
    auto fleet = [](int count) {
        depotready::Input input;
        input.now_ms = 0;
        input.limits = {{0, 500000}, {at(2, 0), 150000}, {at(3, 0), 500000}};
        for (int index = 0; index < count; ++index) {
            const int64_t arrive = static_cast<int64_t>(index) * 60000;
            const int64_t depart = arrive + at(3, 0);
            depotready::Vehicle vehicle = van("t" + std::to_string(index), arrive, depart, index % 5 == 0 ? 7400 : 11000, 20000);
            input.vehicles.push_back(vehicle);
        }
        return input;
    };

    for (const int count : {6, 24, 120}) {
        const depotready::Input input = fleet(count);
        const auto start = std::chrono::steady_clock::now();
        const depotready::Output output = depotready::plan(input);
        const auto stop = std::chrono::steady_clock::now();
        const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(stop - start).count();
        std::cout << "plan " << count << " vehicles: " << ms << " ms, feasible=" << output.all_feasible
                  << " at_risk=" << output.at_risk.size() << "\n";
        // Unoptimized builds are slower; this only guards against a hang.
        // Optimized times are reported from a Release build.
        EXPECT_LT(ms, 60000) << count << " vehicles";
        expect_setpoints_respect_limits(input, output);
    }
}
