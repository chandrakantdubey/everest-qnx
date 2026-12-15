// SPDX-License-Identifier: Apache-2.0
// Copyright Pionix GmbH and Contributors to EVerest
"use strict";

(function () {
  const POLICY_META = [
    { key: "fcfs", label: "FCFS" },
    { key: "edf", label: "EDF" },
    { key: "even_split", label: "EVerest even-split" },
    { key: "depot_ready", label: "DepotReady" },
  ];

  const MS_PER_MIN = 60000;
  const MS_PER_HOUR = 3600000;

  /** Parse an exact integer or rational string ("22000/3") from refsim output. */
  function parseExact(value) {
    if (typeof value === "number") return value;
    const str = String(value).trim();
    const slash = str.indexOf("/");
    if (slash === -1) return Number(str);
    const num = Number(str.slice(0, slash));
    const den = Number(str.slice(slash + 1));
    return num / den;
  }

  function formatClock(ms) {
    const clamped = Math.max(0, Math.round(ms));
    const totalSec = Math.floor(clamped / 1000);
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    return [h, m, s].map((v) => String(v).padStart(2, "0")).join(":");
  }

  function formatKw(watts) {
    return (watts / 1000).toFixed(1) + " kW";
  }

  function formatKwh(wh) {
    return (wh / 1000).toFixed(2) + " kWh";
  }

  function formatSlackMinutes(slackMsStr) {
    if (!slackMsStr) return "-";
    const ms = parseExact(slackMsStr);
    return (ms / MS_PER_MIN).toFixed(1) + "m";
  }

  function parseTimeParam(text) {
    if (!text) return null;
    const m = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/.exec(text.trim());
    if (!m) return null;
    return (Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3] || 0)) * 1000;
  }

  /** Precompute numeric view of a scenario for fast scrubbing. */
  function normalizeScenario(raw) {
    const vans = raw.vans.map((v) => ({
      van_id: v.van_id,
      plug_in: v.plug_in,
      plug_in_ms: parseExact(v.plug_in_ms),
      departure: v.departure,
      departure_ms: parseExact(v.departure_ms),
      needed_wh: parseExact(v.energy_needed_wh),
      max_power_w: parseExact(v.max_power_w),
    }));

    const siteLimits = raw.site_limits.map((s) => ({
      start_ms: parseExact(s.start_ms),
      end_ms: parseExact(s.end_ms),
      limit_w: parseExact(s.limit_w),
    }));

    const policies = {};
    let minStart = Infinity;
    let maxEnd = -Infinity;

    for (const meta of POLICY_META) {
      const pRaw = raw.policies[meta.key];
      if (!pRaw) continue;
      const timeline = pRaw.timeline.map((iv) => {
        const startMs = parseExact(iv.start_ms);
        const endMs = parseExact(iv.end_ms);
        if (startMs < minStart) minStart = startMs;
        if (endMs > maxEnd) maxEnd = endMs;
        const powers = {};
        const delivered = {};
        for (const v of vans) {
          powers[v.van_id] = parseExact(iv.powers_w[v.van_id]);
          delivered[v.van_id] = parseExact(iv.delivered_wh[v.van_id]);
        }
        return {
          startMs,
          endMs,
          siteLimitW: parseExact(iv.site_limit_w),
          totalPowerW: parseExact(iv.total_power_w),
          powers,
          delivered,
        };
      });

      const outcomesById = {};
      for (const o of pRaw.outcomes) {
        outcomesById[o.van_id] = o;
      }

      policies[meta.key] = {
        ready_count: pRaw.ready_count,
        total_vans: pRaw.total_vans,
        slack_check: pRaw.slack_check,
        plus_3pct_test: pRaw.plus_3pct_test,
        outcomes: pRaw.outcomes,
        outcomesById,
        timeline,
      };
    }

    return {
      name: raw.scenario,
      description: raw.description,
      vans,
      siteLimits,
      policies,
      minStart,
      maxEnd,
    };
  }

  /** Interpolate exact delivered energy and instantaneous power at time tMs. */
  function samplePolicyAt(policy, vans, tMs) {
    const tl = policy.timeline;
    const vanState = {};
    for (const v of vans) {
      vanState[v.van_id] = { powerW: 0, deliveredWh: 0 };
    }

    if (!tl.length) {
      return { siteLimitW: 0, totalPowerW: 0, vanState };
    }

    if (tMs <= tl[0].startMs) {
      return {
        siteLimitW: tl[0].siteLimitW,
        totalPowerW: tl[0].totalPowerW,
        vanState,
      };
    }

    const last = tl[tl.length - 1];
    if (tMs >= last.endMs) {
      for (const v of vans) {
        vanState[v.van_id] = {
          powerW: 0,
          deliveredWh: last.delivered[v.van_id],
        };
      }
      return {
        siteLimitW: last.siteLimitW,
        totalPowerW: 0,
        vanState,
      };
    }

    // Binary search for interval [startMs, endMs).
    let lo = 0;
    let hi = tl.length - 1;
    let idx = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const iv = tl[mid];
      if (tMs < iv.startMs) {
        hi = mid - 1;
      } else if (tMs >= iv.endMs) {
        lo = mid + 1;
      } else {
        idx = mid;
        break;
      }
    }

    const iv = tl[idx];
    const prevDelivered = idx > 0 ? tl[idx - 1].delivered : null;
    const elapsedH = (tMs - iv.startMs) / MS_PER_HOUR;
    for (const v of vans) {
      const baseWh = prevDelivered ? prevDelivered[v.van_id] : 0;
      const pW = iv.powers[v.van_id];
      vanState[v.van_id] = {
        powerW: pW,
        deliveredWh: baseWh + pW * elapsedH,
      };
    }

    return {
      siteLimitW: iv.siteLimitW,
      totalPowerW: iv.totalPowerW,
      vanState,
    };
  }

  const state = {
    scenarios: {},
    scenarioKey: "S2-A",
    policyKey: "depot_ready",
    currentTimeMs: 7 * MS_PER_HOUR,
    playing: false,
    speedMinPerSec: 5,
    lastFrameTs: null,
  };

  const els = {
    scenarioDesc: document.getElementById("scenarioDesc"),
    scenarioButtons: document.getElementById("scenarioButtons"),
    policyButtons: document.getElementById("policyButtons"),
    jsonFileInput: document.getElementById("jsonFileInput"),
    kpiClock: document.getElementById("kpiClock"),
    kpiPhase: document.getElementById("kpiPhase"),
    kpiSiteCard: document.getElementById("kpiSiteCard"),
    kpiSitePower: document.getElementById("kpiSitePower"),
    kpiLimitNote: document.getElementById("kpiLimitNote"),
    kpiReadyCard: document.getElementById("kpiReadyCard"),
    kpiReadyCount: document.getElementById("kpiReadyCount"),
    kpiReadyNow: document.getElementById("kpiReadyNow"),
    kpiRiskCard: document.getElementById("kpiRiskCard"),
    kpiRiskSummary: document.getElementById("kpiRiskSummary"),
    kpiSlackNote: document.getElementById("kpiSlackNote"),
    playPauseBtn: document.getElementById("playPauseBtn"),
    stepBackBtn: document.getElementById("stepBackBtn"),
    stepFwdBtn: document.getElementById("stepFwdBtn"),
    speedSelect: document.getElementById("speedSelect"),
    timeScrubber: document.getElementById("timeScrubber"),
    milestoneButtons: document.getElementById("milestoneButtons"),
    siteChart: document.getElementById("siteChart"),
    fleetBody: document.getElementById("fleetBody"),
    activePolicyBadge: document.getElementById("activePolicyBadge"),
    compScenarioName: document.getElementById("compScenarioName"),
    comparisonGrid: document.getElementById("comparisonGrid"),
  };

  function getActiveScenario() {
    return state.scenarios[state.scenarioKey];
  }

  function renderChart(scen, policy, tMs) {
    const svg = els.siteChart;
    const W = 1040;
    const H = 340;
    const pad = { left: 62, right: 24, top: 30, bottom: 40 };
    const plotW = W - pad.left - pad.right;
    const plotH = H - pad.top - pad.bottom;

    const minT = scen.minStart;
    const maxT = scen.maxEnd;
    const maxW = Math.max(48000, ...scen.siteLimits.map((s) => s.limit_w * 1.1));

    const xOf = (t) => pad.left + ((t - minT) / (maxT - minT)) * plotW;
    const yOf = (w) => pad.top + plotH - (w / maxW) * plotH;

    // Build step polyline points for site limit and site draw.
    let limitPts = [];
    let drawPts = [];
    let drawAreaPts = [];
    const tl = policy.timeline;

    if (tl.length) {
      drawAreaPts.push(`${xOf(tl[0].startMs).toFixed(1)},${yOf(0).toFixed(1)}`);
      for (const iv of tl) {
        const x1 = xOf(iv.startMs).toFixed(1);
        const x2 = xOf(iv.endMs).toFixed(1);
        const yl = yOf(iv.siteLimitW).toFixed(1);
        const yd = yOf(iv.totalPowerW).toFixed(1);
        limitPts.push(`${x1},${yl} ${x2},${yl}`);
        drawPts.push(`${x1},${yd} ${x2},${yd}`);
        drawAreaPts.push(`${x1},${yd} ${x2},${yd}`);
      }
      drawAreaPts.push(`${xOf(tl[tl.length - 1].endMs).toFixed(1)},${yOf(0).toFixed(1)}`);
    }

    // Highlight grid curtailment windows (site limit < max site limit).
    const peakLimit = Math.max(...scen.siteLimits.map((s) => s.limit_w));
    const dropBands = scen.siteLimits
      .filter((s) => s.limit_w < peakLimit && s.end_ms > minT && s.start_ms < maxT)
      .map((s) => {
        const bx1 = xOf(Math.max(minT, s.start_ms));
        const bx2 = xOf(Math.min(maxT, s.end_ms));
        const label = `Grid drop: ${Math.round(s.limit_w / 1000)} kW`;
        return `
          <rect x="${bx1.toFixed(1)}" y="${pad.top}" width="${Math.max(1, bx2 - bx1).toFixed(1)}" height="${plotH}"
                fill="#ffedd5" opacity="0.85" />
          <text x="${((bx1 + bx2) / 2).toFixed(1)}" y="${pad.top + 20}" text-anchor="middle"
                font-size="13" font-weight="700" fill="#9a3412">${label}</text>
        `;
      })
      .join("");

    // Y-axis ticks
    const yTicks = [0, 11000, 22000, 33000, 44000]
      .filter((w) => w <= maxW)
      .map((w) => {
        const y = yOf(w).toFixed(1);
        return `
          <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="#e2e8f0" stroke-width="1" />
          <text x="${pad.left - 8}" y="${Number(y) + 4}" text-anchor="end" font-size="12" fill="#475569">${w / 1000} kW</text>
        `;
      })
      .join("");

    // X-axis 30-min ticks
    const xTicks = [];
    const startTick = Math.ceil(minT / (30 * MS_PER_MIN)) * (30 * MS_PER_MIN);
    for (let t = startTick; t <= maxT; t += 30 * MS_PER_MIN) {
      const x = xOf(t).toFixed(1);
      xTicks.push(`
        <line x1="${x}" y1="${pad.top + plotH}" x2="${x}" y2="${pad.top + plotH + 5}" stroke="#64748b" stroke-width="1" />
        <text x="${x}" y="${pad.top + plotH + 22}" text-anchor="middle" font-size="12" fill="#475569">${formatClock(t).slice(0, 5)}</text>
      `);
    }

    const cursorX = xOf(Math.max(minT, Math.min(maxT, tMs))).toFixed(1);

    svg.innerHTML = `
      <rect x="${pad.left}" y="${pad.top}" width="${plotW}" height="${plotH}" fill="#ffffff" stroke="#cbd5e1" />
      ${dropBands}
      ${yTicks}
      ${xTicks.join("")}
      <polygon points="${drawAreaPts.join(" ")}" fill="#0072b2" opacity="0.22" />
      <polyline points="${drawPts.join(" ")}" fill="none" stroke="#0072b2" stroke-width="3" />
      <polyline points="${limitPts.join(" ")}" fill="none" stroke="#d55e00" stroke-width="3" stroke-dasharray="9 5" />
      <line x1="${cursorX}" y1="${pad.top}" x2="${cursorX}" y2="${pad.top + plotH}" stroke="#0f172a" stroke-width="2.5" />
      <circle cx="${cursorX}" cy="${pad.top}" r="4" fill="#0f172a" />
      <text x="${cursorX}" y="${pad.top - 8}" text-anchor="middle" font-size="12" font-weight="700" fill="#0f172a">
        ${formatClock(tMs)}
      </text>
    `;
  }

  function computeVanDisplayStatus(van, live, outcome, tMs, siteLimits) {
    const needed = van.needed_wh;
    const delivered = Math.min(needed, live.deliveredWh);
    const pct = needed > 0 ? Math.min(100, (delivered / needed) * 100) : 100;
    const completionMs = outcome.completion_ms ? parseExact(outcome.completion_ms) : null;
    const finalShortWh = parseExact(outcome.shortfall_wh);

    if (tMs < van.plug_in_ms) {
      return {
        label: "NOT ARRIVED",
        css: "status-idle",
        barCss: "",
        delivered,
        pct,
      };
    }

    if (completionMs !== null && tMs >= completionMs) {
      return {
        label: "READY",
        css: "status-ready",
        barCss: "is-ready",
        delivered: needed,
        pct: 100,
      };
    }

    if (tMs >= van.departure_ms) {
      if (outcome.ready) {
        return {
          label: "READY",
          css: "status-ready",
          barCss: "is-ready",
          delivered: needed,
          pct: 100,
        };
      }
      return {
        label: `SHORT -${outcome.shortfall_kwh} kWh`,
        css: "status-risk",
        barCss: "is-risk",
        delivered,
        pct,
      };
    }

    // Plugged in and still before departure: check physical remaining capacity or known shortfall.
    const remHours = (van.departure_ms - tMs) / MS_PER_HOUR;
    const maxPossibleMoreWh = remHours * van.max_power_w;
    const shortfallFromNow = needed - (delivered + maxPossibleMoreWh);
    const peakLimit = Math.max(...siteLimits.map((s) => s.limit_w));
    const inDrop = siteLimits.some(
      (s) => s.limit_w < peakLimit && s.start_ms <= tMs && tMs < s.end_ms
    );

    if (shortfallFromNow > 0.5 || (!outcome.ready && inDrop && finalShortWh > 0)) {
      const estShortKwh =
        shortfallFromNow > 0.5
          ? (shortfallFromNow / 1000).toFixed(2)
          : Number(outcome.shortfall_kwh).toFixed(2);
      return {
        label: `AT RISK (short ${estShortKwh} kWh)`,
        css: "status-risk",
        barCss: "is-risk",
        delivered,
        pct,
      };
    }

    if (live.powerW > 0) {
      return {
        label: "CHARGING",
        css: "status-charging",
        barCss: "",
        delivered,
        pct,
      };
    }

    return {
      label: "WAITING",
      css: "status-waiting",
      barCss: "",
      delivered,
      pct,
    };
  }

  function renderFleet(scen, policy, snap, tMs) {
    const rows = scen.vans.map((van) => {
      const live = snap.vanState[van.van_id];
      const outcome = policy.outcomesById[van.van_id];
      const st = computeVanDisplayStatus(van, live, outcome, tMs, scen.siteLimits);

      const capLimited = van.max_power_w < 11000;
      const capTag = `<span class="cap-tag ${capLimited ? "is-limited" : ""}">${(van.max_power_w / 1000).toFixed(1)} kW</span>`;

      let outcomeHtml = "";
      if (outcome.ready) {
        outcomeHtml = `<span class="status-badge status-ready">READY &middot; ${outcome.completion_time.slice(0, 5)} (slack ${formatSlackMinutes(outcome.slack_ms)})</span>`;
      } else {
        outcomeHtml = `<span class="status-badge status-risk">AT RISK &middot; short ${outcome.shortfall_kwh} kWh</span>`;
      }

      return `
        <tr>
          <td>
            <div class="van-cell">
              <span class="van-id">${van.van_id}</span>
              ${capTag}
            </div>
          </td>
          <td class="mono">${van.plug_in.slice(0, 5)} &rarr; ${van.departure.slice(0, 5)}</td>
          <td class="energy-cell">
            <div class="energy-bar-track">
              <div class="energy-bar-fill ${st.barCss}" style="width:${st.pct.toFixed(1)}%"></div>
            </div>
            <div class="energy-numbers mono">${formatKwh(st.delivered)} / ${formatKwh(van.needed_wh)} (${st.pct.toFixed(0)}%)</div>
          </td>
          <td class="mono"><strong>${formatKw(live.powerW)}</strong></td>
          <td><span class="status-badge ${st.css}">${st.label}</span></td>
          <td>${outcomeHtml}</td>
        </tr>
      `;
    });

    els.fleetBody.innerHTML = rows.join("");
  }

  function renderComparison(scen) {
    els.compScenarioName.textContent = scen.name;
    const cards = POLICY_META.map((meta) => {
      const p = scen.policies[meta.key];
      if (!p) return "";
      const active = meta.key === state.policyKey;
      const full = p.ready_count === p.total_vans;
      const shorts = p.outcomes
        .filter((o) => !o.ready)
        .map((o) => `${o.van_id} short ${o.shortfall_kwh} kWh`);
      const detail = shorts.length
        ? shorts.join("; ")
        : `All ${p.total_vans} ready (min slack ${formatSlackMinutes(p.slack_check.min_observed_ms)})`;
      const plus3 = p.plus_3pct_test
        ? `+3% test: ${p.plus_3pct_test.surged_ready_count}/${p.total_vans}`
        : "";

      return `
        <button type="button" class="comp-card ${active ? "is-active" : ""}" data-policy="${meta.key}">
          <div class="comp-top">
            <span class="comp-title">${meta.label}</span>
            <span class="comp-score mono ${full ? "is-full" : "is-partial"}">${p.ready_count}/${p.total_vans}</span>
          </div>
          <div class="comp-detail">${detail}</div>
          <div class="comp-detail mono">${plus3}</div>
        </button>
      `;
    });
    els.comparisonGrid.innerHTML = cards.join("");

    for (const btn of els.comparisonGrid.querySelectorAll(".comp-card")) {
      btn.addEventListener("click", () => {
        state.policyKey = btn.dataset.policy;
        renderAll();
      });
    }
  }

  function renderMilestones(scen) {
    const milestones = [
      { label: "04:00 Start", ms: scen.minStart },
      { label: "05:20 E1/E2 In", ms: 5 * MS_PER_HOUR + 20 * MS_PER_MIN },
      { label: "05:30 Power Drop", ms: 5 * MS_PER_HOUR + 30 * MS_PER_MIN },
      { label: "06:10 Crunch", ms: 6 * MS_PER_HOUR + 10 * MS_PER_MIN },
      { label: "06:30 E1/E2 Out", ms: 6 * MS_PER_HOUR + 30 * MS_PER_MIN },
      { label: "07:00 V4 Out", ms: 7 * MS_PER_HOUR },
      { label: "08:00 End", ms: scen.maxEnd },
    ].filter((m) => m.ms >= scen.minStart && m.ms <= scen.maxEnd);

    els.milestoneButtons.innerHTML = milestones
      .map(
        (m) =>
          `<button type="button" class="milestone-btn" data-ms="${m.ms}">${m.label}</button>`
      )
      .join("");

    for (const btn of els.milestoneButtons.querySelectorAll(".milestone-btn")) {
      btn.addEventListener("click", () => {
        state.playing = false;
        state.currentTimeMs = Number(btn.dataset.ms);
        renderAll();
      });
    }
  }

  function renderAll() {
    const scen = getActiveScenario();
    if (!scen) return;
    const policy = scen.policies[state.policyKey];
    if (!policy) return;

    const tMs = Math.max(scen.minStart, Math.min(scen.maxEnd, state.currentTimeMs));
    state.currentTimeMs = tMs;

    els.scenarioDesc.textContent = `${scen.name}: ${scen.description}`;

    for (const btn of els.scenarioButtons.querySelectorAll(".seg-btn")) {
      btn.classList.toggle("active", btn.dataset.scenario === state.scenarioKey);
    }
    for (const btn of els.policyButtons.querySelectorAll(".seg-btn")) {
      const pk = btn.dataset.policy;
      const pObj = scen.policies[pk];
      const label = POLICY_META.find((m) => m.key === pk).label;
      btn.textContent = pObj ? `${label} (${pObj.ready_count}/${pObj.total_vans})` : label;
      btn.classList.toggle("active", pk === state.policyKey);
    }

    const activeLabel = POLICY_META.find((m) => m.key === state.policyKey).label;
    els.activePolicyBadge.textContent = `Policy: ${activeLabel}`;

    els.timeScrubber.min = String(scen.minStart);
    els.timeScrubber.max = String(scen.maxEnd);
    els.timeScrubber.value = String(Math.round(tMs));
    els.playPauseBtn.textContent = state.playing ? "Pause" : "Play";

    const snap = samplePolicyAt(policy, scen.vans, tMs);

    els.kpiClock.textContent = formatClock(tMs);
    const peakLimit = Math.max(...scen.siteLimits.map((s) => s.limit_w));
    const inDrop = snap.siteLimitW < peakLimit;
    els.kpiPhase.textContent = inDrop
      ? "GRID CURTAILMENT ACTIVE"
      : tMs < 5 * MS_PER_HOUR + 30 * MS_PER_MIN
        ? "Pre-curtailment"
        : "Grid restored (44 kW)";
    els.kpiSitePower.textContent = `${formatKw(snap.totalPowerW).replace(" kW", "")} / ${formatKw(snap.siteLimitW)}`;
    els.kpiLimitNote.textContent = inDrop
      ? `Site capped at ${formatKw(snap.siteLimitW)}`
      : "Full depot limit";
    els.kpiSiteCard.className = `kpi-card ${inDrop ? "is-warn" : ""}`;

    const readyNow = scen.vans.filter((v) => {
      const o = policy.outcomesById[v.van_id];
      const comp = o.completion_ms ? parseExact(o.completion_ms) : null;
      return comp !== null && tMs >= comp;
    }).length;
    els.kpiReadyCount.textContent = `${policy.ready_count} / ${policy.total_vans}`;
    els.kpiReadyNow.textContent = `${readyNow} charged by ${formatClock(tMs).slice(0, 5)}`;
    els.kpiReadyCard.className = `kpi-card ${policy.ready_count === policy.total_vans ? "is-ok" : "is-risk"}`;

    const shorts = policy.outcomes.filter((o) => !o.ready);
    if (shorts.length === 0) {
      els.kpiRiskSummary.textContent = "0 at risk";
      els.kpiRiskCard.className = "kpi-card is-ok";
    } else {
      els.kpiRiskSummary.textContent = shorts
        .map((o) => `${o.van_id}: -${o.shortfall_kwh} kWh`)
        .join(", ");
      els.kpiRiskCard.className = "kpi-card is-risk";
    }
    els.kpiSlackNote.textContent = `Min slack: ${formatSlackMinutes(policy.slack_check.min_observed_ms)}`;

    renderChart(scen, policy, tMs);
    renderFleet(scen, policy, snap, tMs);
    renderComparison(scen);
  }

  function tick(ts) {
    if (state.playing) {
      if (state.lastFrameTs !== null) {
        const dtSec = (ts - state.lastFrameTs) / 1000;
        const advanceMs = dtSec * state.speedMinPerSec * MS_PER_MIN;
        const scen = getActiveScenario();
        state.currentTimeMs += advanceMs;
        if (state.currentTimeMs >= scen.maxEnd) {
          state.currentTimeMs = scen.maxEnd;
          state.playing = false;
        }
        renderAll();
      }
      state.lastFrameTs = ts;
    } else {
      state.lastFrameTs = null;
    }
    window.requestAnimationFrame(tick);
  }

  function bindEvents() {
    els.scenarioButtons.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-scenario]");
      if (!btn) return;
      state.scenarioKey = btn.dataset.scenario;
      renderMilestones(getActiveScenario());
      renderAll();
    });

    els.policyButtons.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-policy]");
      if (!btn) return;
      state.policyKey = btn.dataset.policy;
      renderAll();
    });

    els.playPauseBtn.addEventListener("click", () => {
      const scen = getActiveScenario();
      if (!state.playing && state.currentTimeMs >= scen.maxEnd) {
        state.currentTimeMs = scen.minStart;
      }
      state.playing = !state.playing;
      renderAll();
    });

    els.stepBackBtn.addEventListener("click", () => {
      state.playing = false;
      state.currentTimeMs -= MS_PER_MIN;
      renderAll();
    });

    els.stepFwdBtn.addEventListener("click", () => {
      state.playing = false;
      state.currentTimeMs += MS_PER_MIN;
      renderAll();
    });

    els.speedSelect.addEventListener("change", () => {
      state.speedMinPerSec = Number(els.speedSelect.value);
    });

    els.timeScrubber.addEventListener("input", () => {
      state.playing = false;
      state.currentTimeMs = Number(els.timeScrubber.value);
      renderAll();
    });

    els.siteChart.addEventListener("click", (ev) => {
      const scen = getActiveScenario();
      const rect = els.siteChart.getBoundingClientRect();
      const svgX = ((ev.clientX - rect.left) / rect.width) * 1040;
      const frac = Math.max(0, Math.min(1, (svgX - 62) / (1040 - 62 - 24)));
      state.playing = false;
      state.currentTimeMs = scen.minStart + frac * (scen.maxEnd - scen.minStart);
      renderAll();
    });

    els.jsonFileInput.addEventListener("change", async (ev) => {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      const text = await file.text();
      const parsed = JSON.parse(text);
      const list = Array.isArray(parsed) ? parsed : [parsed];
      for (const item of list) {
        const norm = normalizeScenario(item);
        state.scenarios[norm.name] = norm;
        state.scenarioKey = norm.name;
      }
      renderMilestones(getActiveScenario());
      renderAll();
    });

    window.addEventListener("keydown", (ev) => {
      if (ev.code === "Space" && ev.target === document.body) {
        ev.preventDefault();
        els.playPauseBtn.click();
      }
    });
  }

  async function init() {
    if (window.REFSIM_SCENARIOS) {
      for (const [key, raw] of Object.entries(window.REFSIM_SCENARIOS)) {
        state.scenarios[key] = normalizeScenario(raw);
      }
    }

    // When served over http(s), also refresh directly from data/*.json.
    if (window.location.protocol === "http:" || window.location.protocol === "https:") {
      try {
        const [rA, rB] = await Promise.all([
          fetch("data/s2a.json"),
          fetch("data/s2b.json"),
        ]);
        if (rA.ok && rB.ok) {
          const [jA, jB] = await Promise.all([rA.json(), rB.json()]);
          state.scenarios["S2-A"] = normalizeScenario(jA[0]);
          state.scenarios["S2-B"] = normalizeScenario(jB[0]);
        }
      } catch (_) {
        // Fallback to window.REFSIM_SCENARIOS already loaded.
      }
    }

    const params = new URLSearchParams(window.location.search);
    const qScen = params.get("scenario");
    const qPol = params.get("policy");
    const qTime = parseTimeParam(params.get("t"));
    if (qScen && state.scenarios[qScen]) state.scenarioKey = qScen;
    if (qPol && getActiveScenario().policies[qPol]) state.policyKey = qPol;
    if (qTime !== null) state.currentTimeMs = qTime;

    bindEvents();
    renderMilestones(getActiveScenario());
    renderAll();
    window.requestAnimationFrame(tick);
  }

  init();
})();
