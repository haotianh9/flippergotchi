/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* FlipperGotchi Local Radio Observatory — 100% Offline Canvas/SVG Controller */

"use strict";

const state = {
  sessions: [],
  filteredSessions: [],
  totalSessionCount: 0,
  activeSessionId: null,
  activeTab: "spectrum",
  sessionFilter: "all",
  sessionSearchQuery: "",
  sessionBandFilter: "all",
  sessionDecodedOnly: false,
  autoRefreshMs: 0,
  autoRefreshTimer: null,
  refreshInFlight: false,
  liveStatus: null,
  overview: null,
  spectrum: null,
  waterfall: null,
  iq: null,
  cellular: null,
  sky: null,
  selectedPassId: null,
  customTleActive: false,
  activeDecodeJobId: null,
  decodeJobPollTimer: null,
};

const $ = (id) => document.getElementById(id);

function escHtml(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtNum(v, digits = 2, fallback = "n/a") {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return fallback;
  return Number(v).toFixed(digits);
}

function showStatus(msg, isErr = false) {
  const el = $("global-status");
  if (!msg) {
    el.classList.add("hidden");
    return;
  }
  el.textContent = msg;
  el.classList.remove("hidden", "err");
  if (isErr) el.classList.add("err");
}

async function apiJson(url, options = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await resp.json();
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

function renderKpis(containerId, items) {
  const el = $(containerId);
  el.innerHTML = items
    .map(
      (it) =>
        `<div class="kpi"><div class="kpi-label">${escHtml(it.label)}</div>` +
        `<div class="kpi-value">${escHtml(it.value)}</div>` +
        (it.sub ? `<div class="kpi-sub">${escHtml(it.sub)}</div>` : "") +
        `</div>`
    )
    .join("");
}

function setupCanvas(canvas, cssHeight) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const rect = canvas.parentElement.getBoundingClientRect();
  const w = Math.max(320, Math.floor(rect.width || 720));
  const h = cssHeight;
  canvas.width = Math.floor(w * dpr);
  canvas.height = Math.floor(h * dpr);
  canvas.style.height = `${h}px`;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h };
}

/* ==================== COLORMAPS ==================== */

function lerpRgb(stops, t) {
  const x = Math.max(0, Math.min(1, t));
  const idx = x * (stops.length - 1);
  const lo = Math.floor(idx);
  const hi = Math.min(stops.length - 1, lo + 1);
  const f = idx - lo;
  return [
    Math.round(stops[lo][0] + (stops[hi][0] - stops[lo][0]) * f),
    Math.round(stops[lo][1] + (stops[hi][1] - stops[lo][1]) * f),
    Math.round(stops[lo][2] + (stops[hi][2] - stops[lo][2]) * f),
  ];
}

const COLORMAPS = {
  viridis: [
    [68, 1, 84],
    [59, 82, 139],
    [33, 145, 140],
    [94, 201, 98],
    [253, 231, 37],
  ],
  plasma: [
    [13, 8, 135],
    [126, 3, 168],
    [204, 71, 120],
    [248, 149, 64],
    [240, 249, 33],
  ],
  inferno: [
    [0, 0, 4],
    [87, 16, 110],
    [188, 55, 84],
    [249, 142, 9],
    [252, 255, 164],
  ],
  gray: [
    [12, 16, 24],
    [120, 132, 148],
    [242, 248, 255],
  ],
};

/* ==================== TAB SWITCHING ==================== */

function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
  loadActiveTabData();
}

async function loadActiveTabData() {
  showStatus("");
  try {
    if (state.activeTab === "spectrum") await loadSpectrum();
    else if (state.activeTab === "waterfall") await loadWaterfall();
    else if (state.activeTab === "iq") await loadIq();
    else if (state.activeTab === "cellular") await loadCellular(false);
    else if (state.activeTab === "sky") {
      if (!state.sky) await loadSky(false);
      else renderSky(state.sky);
    } else if (state.activeTab === "sessions") {
      await fetchFilteredSessions();
      await loadOverview();
    }
  } catch (err) {
    showStatus(`Error loading ${state.activeTab}: ${err.message}`, true);
  }
}

/* ==================== BOOTSTRAP, LIVE STATUS & SESSIONS ==================== */

function buildSessionsFilterQuery() {
  const params = new URLSearchParams();
  if (state.sessionSearchQuery.trim()) params.set("q", state.sessionSearchQuery.trim());
  if (state.sessionFilter && state.sessionFilter !== "all") params.set("kind", state.sessionFilter);
  if (state.sessionBandFilter && state.sessionBandFilter !== "all") params.set("band", state.sessionBandFilter);
  if (state.sessionDecodedOnly) params.set("decoded_only", "1");
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

async function fetchLiveStatus() {
  const live = await apiJson("/api/live/status");
  state.liveStatus = live;
  renderLiveStatus(live);
  return live;
}

function fmtDurationS(sec) {
  if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "n/a";
  const total = Math.max(0, Math.round(Number(sec)));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}h${String(m).padStart(2, "0")}m${String(s).padStart(2, "0")}s`;
  if (m > 0) return `${m}m${String(s).padStart(2, "0")}s`;
  return `${s}s`;
}

function renderUiDecodeQueueBadge(queue) {
  const qBadge = $("badge-decode-queue");
  if (!qBadge || !queue) return;
  const pend = queue.pending_count ?? 0;
  const maxP = queue.max_pending ?? 8;
  const act = queue.active_count ?? 0;
  const rej = queue.jobs_rejected_429 ?? 0;
  qBadge.textContent = `UI Q: ${pend}/${maxP}` + (act ? " (RUN)" : "") + (rej ? ` 429:${rej}` : "");
  if (rej > 0) qBadge.className = "badge badge-err";
  else if (act > 0 || pend > 0) qBadge.className = "badge badge-warn";
  else qBadge.className = "badge badge-muted";
}

function renderLiveStatus(live) {
  const badge = $("badge-live");
  const banner = $("live-acquisition-banner");
  const dot = $("live-banner-dot");
  const title = $("live-banner-title");
  const detail = $("live-banner-detail");
  const metricsEl = $("live-banner-metrics");
  const openBtn = $("btn-live-open");

  if (live && live.ui_decode_queue) {
    renderUiDecodeQueueBadge(live.ui_decode_queue);
  }

  if (!live || !live.latest) {
    badge.className = "badge badge-muted";
    badge.textContent = "LIVE: IDLE";
    banner.classList.add("hidden");
    if (metricsEl) metricsEl.classList.add("hidden");
    return;
  }

  const latest = live.latest;
  const active = Boolean(live.active);
  badge.className = `badge ${active ? "badge-ok" : "badge-info"}`;
  badge.textContent = active
    ? `LIVE: ${String(latest.state || "running").toUpperCase()}`
    : `LAST RUN: ${String(latest.state || "completed").toUpperCase()}`;

  banner.classList.remove("hidden", "idle");
  if (!active) banner.classList.add("idle");
  dot.className = `live-dot ${active ? "active" : ""}`;
  title.textContent = active
    ? `Live Acquisition Active (${latest.run_id})`
    : `Latest Observatory Run (${latest.run_id})`;

  const cycleSuffix = latest.cycles_total === 0
    ? "/continuous"
    : (latest.cycles_total !== null && latest.cycles_total !== undefined ? "/" + latest.cycles_total : "");
  const parts = [
    `state=${latest.state}`,
    latest.band ? `band=${latest.band}` : null,
    latest.cycle !== null && latest.cycle !== undefined
      ? `cycle=${latest.cycle}${cycleSuffix}`
      : null,
    latest.current_freq_mhz !== null && latest.current_freq_mhz !== undefined
      ? `freq=${fmtNum(latest.current_freq_mhz, 1)} MHz`
      : null,
    `bursts=${latest.bursts_captured ?? 0}`,
    `decoded=${latest.decoded_bursts ?? 0} (LTE MIB ${latest.lte_mib_decoded ?? 0}, NR MIB ${latest.nr_mib_decoded ?? 0})`,
    latest.rf_owner ? `rf=${latest.rf_owner}` : null,
    latest.baud ? `baud=${latest.baud}` : null,
    latest.message ? `event=${latest.message}` : null,
    latest.failures_count ? `failures=${latest.failures_count}` : null,
    latest.updated_at_utc ? `updated=${latest.updated_at_utc}` : null,
  ].filter(Boolean);
  detail.textContent = parts.join(" | ");

  if (metricsEl) {
    const chips = [];
    const segCnt = latest.segment_count ?? latest.segments_count ?? 0;
    if (latest.is_segmented || segCnt > 0 || latest.decode_mode || latest.phase_mode) {
      chips.push(
        `<span class="live-chip"><strong>SEGMENTS</strong> ${escHtml(segCnt)} ` +
        `(done ${escHtml(latest.decode_segments_completed ?? latest.segments_decoded ?? 0)}, ` +
        `pend ${escHtml(latest.segments_pending ?? 0)})</span>`
      );
      if (latest.elapsed_s !== null && latest.elapsed_s !== undefined) {
        const durStr = latest.duration_budget_s
          ? ` / ${fmtDurationS(latest.duration_budget_s)}`
          : "";
        chips.push(`<span class="live-chip"><strong>RUNTIME</strong> ${escHtml(fmtDurationS(latest.elapsed_s) + durStr)}</span>`);
      }
      if (latest.disk_used_mb !== null && latest.disk_used_mb !== undefined) {
        const budStr = latest.disk_budget_mb
          ? ` / ${fmtNum(latest.disk_budget_mb, 1)} MB (${fmtNum(latest.disk_usage_pct, 1)}%)`
          : " MB";
        const warnCls = (latest.disk_usage_pct ?? 0) >= 85 ? " warn" : "";
        chips.push(`<span class="live-chip${warnCls}"><strong>DISK</strong> ${fmtNum(latest.disk_used_mb, 2)}${escHtml(budStr)}</span>`);
      }
      if (latest.decode_mode) {
        chips.push(`<span class="live-chip ok"><strong>DECODE</strong> ${escHtml(latest.decode_mode)}</span>`);
      }
      const qMax = latest.decode_queue_max ? `/${latest.decode_queue_max}` : "";
      const qDepth = latest.decode_queue_depth ?? 0;
      const qHwm = latest.decode_queue_high_water ?? 0;
      const bpWaits = latest.decode_backpressure_waits ?? 0;
      const bpDef = latest.decode_backpressure_deferred ?? 0;
      const qWarn = (bpWaits > 0 || bpDef > 0) ? " warn" : "";
      chips.push(
        `<span class="live-chip${qWarn}"><strong>QUEUE</strong> depth=${escHtml(qDepth)}${escHtml(qMax)} ` +
        `hwm=${escHtml(qHwm)} done=${escHtml(latest.decode_segments_completed ?? 0)}` +
        (bpWaits || bpDef ? ` bp=${bpWaits}w/${bpDef}d` : "") +
        `</span>`
      );
      if (latest.phase_mode) {
        const jitInfo = (latest.jitter_min_ms !== null && latest.jitter_min_ms !== undefined && latest.jitter_max_ms !== null && latest.jitter_max_ms !== undefined)
          ? ` (${fmtNum(latest.jitter_min_ms, 0)}-${fmtNum(latest.jitter_max_ms, 0)}ms)`
          : "";
        chips.push(`<span class="live-chip"><strong>PHASE</strong> ${escHtml(latest.phase_mode + jitInfo)}</span>`);
      }
    }
    if (live.ui_decode_queue) {
      const uq = live.ui_decode_queue;
      chips.push(
        `<span class="live-chip"><strong>UI DECODE Q</strong> ${escHtml(uq.pending_count)}/${escHtml(uq.max_pending)} ` +
        `(workers=${escHtml(uq.max_workers)}, done=${escHtml(uq.jobs_completed)}` +
        (uq.jobs_rejected_429 ? `, 429=${escHtml(uq.jobs_rejected_429)}` : "") +
        `)</span>`
      );
    }
    if (chips.length) {
      metricsEl.innerHTML = chips.join("");
      metricsEl.classList.remove("hidden");
    } else {
      metricsEl.classList.add("hidden");
    }
  }

  if (latest.matched_session_id) {
    openBtn.dataset.sid = latest.matched_session_id;
    openBtn.classList.remove("hidden");
  } else {
    openBtn.classList.add("hidden");
  }
}

async function fetchFilteredSessions() {
  const qs = buildSessionsFilterQuery();
  const resp = await apiJson(`/api/sessions${qs}`);
  state.filteredSessions = resp.sessions || [];
  state.totalSessionCount = resp.total_count ?? state.filteredSessions.length;
  renderSessionsList();
  return resp;
}

async function loadHealthAndSessions(refreshDisk = false) {
  const [health, sessResp, liveResp] = await Promise.all([
    apiJson("/api/health"),
    apiJson(`/api/sessions${refreshDisk ? "?refresh=1" : ""}`),
    apiJson("/api/live/status"),
  ]);
  $("badge-localhost").textContent = health.localhost_only
    ? `LOCALHOST ${health.host}:${health.port}`
    : `${health.host}:${health.port}`;
  $("badge-dsp").textContent = `DSP: sdr + WP3 cellular (${health.has_numpy ? "NumPy" : "stdlib"})`;
  if (health.decode_queue) {
    renderUiDecodeQueueBadge(health.decode_queue);
  }
  state.liveStatus = liveResp;
  renderLiveStatus(liveResp);

  state.sessions = sessResp.sessions || [];
  state.totalSessionCount = sessResp.total_count ?? state.sessions.length;
  const sel = $("global-session-select");
  sel.innerHTML = state.sessions
    .map((s) => `<option value="${escHtml(s.id)}">${escHtml(s.title)}</option>`)
    .join("");

  if (!state.activeSessionId || !state.sessions.some((s) => s.id === state.activeSessionId)) {
    state.activeSessionId = state.sessions.length ? state.sessions[0].id : null;
  }
  if (state.activeSessionId) {
    sel.value = state.activeSessionId;
  }
  await syncBurstSelectors();
  if (
    state.sessionSearchQuery.trim() ||
    state.sessionFilter !== "all" ||
    state.sessionBandFilter !== "all" ||
    state.sessionDecodedOnly
  ) {
    await fetchFilteredSessions();
  } else {
    state.filteredSessions = state.sessions;
    renderSessionsList();
  }
}

function setAutoRefreshInterval(ms) {
  state.autoRefreshMs = Number(ms) || 0;
  if (state.autoRefreshTimer !== null) {
    clearInterval(state.autoRefreshTimer);
    state.autoRefreshTimer = null;
  }
  if (state.autoRefreshMs > 0) {
    state.autoRefreshTimer = setInterval(runAutoRefreshTick, state.autoRefreshMs);
  }
}

async function runAutoRefreshTick() {
  if (state.refreshInFlight) return;
  state.refreshInFlight = true;
  try {
    const prevCount = state.overview ? state.overview.burst_count : null;
    await loadHealthAndSessions(false);
    const curCount = state.overview ? state.overview.burst_count : null;
    if (state.activeTab === "sessions") {
      await loadOverview();
    } else if (state.activeTab === "spectrum" || state.activeTab === "waterfall" || state.activeTab === "iq") {
      if (curCount !== prevCount || (state.liveStatus && state.liveStatus.active)) {
        await loadActiveTabData();
      }
    } else if (state.activeTab === "cellular" && curCount !== prevCount) {
      await loadCellular(false);
    }
  } catch (err) {
    showStatus(`Auto-refresh error: ${err.message}`, true);
  } finally {
    state.refreshInFlight = false;
  }
}

async function syncBurstSelectors() {
  if (!state.activeSessionId) return;
  const ov = await apiJson(`/api/session/${encodeURIComponent(state.activeSessionId)}/overview`);
  state.overview = ov;

  const specBurst = $("spec-burst");
  const iqBurst = $("iq-burst");
  const n = ov.burst_count || 0;
  specBurst.innerHTML =
    `<option value="all">All (${n} burst${n === 1 ? "" : "s"}, gap-aware avg)</option>` +
    Array.from({ length: n }, (_, i) => `<option value="${i}">Burst ${i}</option>`).join("");
  iqBurst.innerHTML = Array.from(
    { length: Math.max(1, n) },
    (_, i) => `<option value="${i}">Burst ${i}</option>`
  ).join("");
}

/* ==================== TAB 1: SPECTRUM ==================== */

async function loadSpectrum() {
  if (!state.activeSessionId) return;
  const burst = $("spec-burst").value || "all";
  const fft = $("spec-fft").value || "512";
  const win = $("spec-window").value || "hann";
  const rmDc = $("spec-remove-dc").checked ? "1" : "0";
  const data = await apiJson(
    `/api/session/${encodeURIComponent(state.activeSessionId)}/spectrum?burst=${encodeURIComponent(burst)}&fft_size=${fft}&window=${win}&remove_dc=${rmDc}`
  );
  state.spectrum = data;

  const notice = $("spec-non-iq-notice");
  const content = $("spec-iq-content");
  if (!data.iq_available) {
    content.classList.add("hidden");
    notice.classList.remove("hidden");
    const chSummary = (data.wifi_channels || [])
      .map((c) => `Ch ${c.channel}: score=${fmtNum(c.score, 2)}, RSSI=${fmtNum(c.rssi_mean, 1)} dBm, APs=${c.unique_aps}`)
      .join(" | ");
    notice.innerHTML =
      `<strong>No raw IQ8 baseband in this session (${escHtml(data.session_kind)}).</strong> ${escHtml(data.reason)}` +
      (chSummary ? `<br><span class="readout">${escHtml(chSummary)}</span>` : "");
    return;
  }

  notice.classList.add("hidden");
  content.classList.remove("hidden");
  $("spec-cal-note").textContent = data.calibration_note || "";

  renderKpis("spec-kpis", [
    { label: "Peak Freq", value: `${fmtNum(data.peak_freq_mhz, 3)} MHz`, sub: `Center ${fmtNum(data.center_freq_mhz, 2)} MHz` },
    { label: "Peak / Noise", value: `${fmtNum(data.peak_db, 1)} / ${fmtNum(data.noise_floor_db, 1)} dB`, sub: `SNR ${fmtNum(data.snr_db, 2)} dB` },
    { label: "CFAR Hits", value: String((data.cfar_detections || []).length), sub: `FFT ${data.fft_size} (${data.window})` },
    { label: "Spurs", value: String(data.spur_count || 0), sub: `DC prom ${fmtNum(data.dc_spur_prominence_db, 1)} dB` },
    { label: "Spectral Flatness", value: fmtNum(data.spectral_flatness, 4), sub: `Dyn range ${fmtNum(data.dynamic_range_db, 1)} dB` },
    { label: "Clipping", value: `${fmtNum(data.clipping_pct, 3)}%`, sub: `Headroom ${fmtNum(data.headroom_db, 1)} dB` },
  ]);

  drawSpectrumCanvas(data, null);

  const cfarBody = $("table-cfar").querySelector("tbody");
  const cfarList = data.cfar_detections || [];
  cfarBody.innerHTML = cfarList.length
    ? cfarList
        .map(
          (d, idx) =>
            `<tr><td>${idx + 1}</td><td>${fmtNum(d.freq_mhz, 4)}</td><td>${fmtNum(d.offset_khz, 1)}</td>` +
            `<td>${fmtNum(d.peak_db, 2)}</td><td>${fmtNum(d.threshold_db, 2)}</td>` +
            `<td>${fmtNum(d.snr_db, 2)}</td><td>${fmtNum(d.bandwidth_khz, 1)}</td></tr>`
        )
        .join("")
    : `<tr><td colspan="7" class="muted">No CA-CFAR detections above threshold.</td></tr>`;

  const spurBody = $("table-spurs").querySelector("tbody");
  const spurs = data.spurs || [];
  spurBody.innerHTML = spurs.length
    ? spurs
        .map(
          (s, idx) =>
            `<tr><td>${idx + 1}</td><td>${fmtNum(s.freq_mhz, 4)}</td><td>${fmtNum(s.offset_khz, 1)}</td>` +
            `<td>${fmtNum(s.power_db, 2)}</td><td>${fmtNum(s.local_floor_db, 2)}</td>` +
            `<td>+${fmtNum(s.prominence_db, 2)}</td></tr>`
        )
        .join("")
    : `<tr><td colspan="6" class="muted">No narrowband spurs above threshold.</td></tr>`;
}

function drawSpectrumCanvas(data, hoverIdx) {
  const canvas = $("canvas-spectrum");
  const { ctx, w, h } = setupCanvas(canvas, 320);
  const pad = { l: 58, r: 20, t: 18, b: 38 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  ctx.fillStyle = "#070b11";
  ctx.fillRect(0, 0, w, h);

  const freqs = data.freqs_mhz || [];
  const psd = data.psd_db || [];
  const thr = data.cfar_threshold_db || [];
  if (!psd.length) return;

  const yMin = Math.floor((Math.min(...psd, data.noise_floor_db) - 6) / 10) * 10;
  const yMax = Math.ceil((Math.max(...psd, ...thr) + 6) / 10) * 10;
  const xMap = (i) => pad.l + (i / Math.max(1, psd.length - 1)) * pw;
  const yMap = (db) => pad.t + ph - ((db - yMin) / Math.max(1, yMax - yMin)) * ph;

  // Grid & axes.
  ctx.strokeStyle = "#1b283c";
  ctx.lineWidth = 1;
  ctx.font = "11px ui-monospace, monospace";
  ctx.fillStyle = "#8ea3bf";

  for (let i = 0; i <= 5; i++) {
    const db = yMin + ((yMax - yMin) * i) / 5;
    const y = yMap(db);
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(w - pad.r, y);
    ctx.stroke();
    ctx.fillText(`${db.toFixed(0)} dB`, 6, y + 4);
  }
  for (let i = 0; i <= 6; i++) {
    const idx = Math.round(((freqs.length - 1) * i) / 6);
    const x = xMap(idx);
    ctx.beginPath();
    ctx.moveTo(x, pad.t);
    ctx.lineTo(x, h - pad.b);
    ctx.stroke();
    const lbl = `${freqs[idx].toFixed(2)}`;
    ctx.fillText(lbl, x - 18, h - 14);
  }
  ctx.fillText("Frequency (MHz)", pad.l + pw / 2 - 48, h - 2);

  // Noise floor dashed line.
  const yNf = yMap(data.noise_floor_db);
  ctx.save();
  ctx.strokeStyle = "#94a3b8";
  ctx.setLineDash([6, 4]);
  ctx.beginPath();
  ctx.moveTo(pad.l, yNf);
  ctx.lineTo(w - pad.r, yNf);
  ctx.stroke();
  ctx.restore();

  // CFAR threshold dotted curve.
  if (thr.length === psd.length) {
    ctx.save();
    ctx.strokeStyle = "#f59e0b";
    ctx.setLineDash([3, 3]);
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    thr.forEach((v, i) => {
      const x = xMap(i);
      const y = yMap(Math.min(yMax, Math.max(yMin, v)));
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.restore();
  }

  // PSD curve + soft area fill.
  ctx.beginPath();
  psd.forEach((v, i) => {
    const x = xMap(i);
    const y = yMap(v);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = "#38bdf8";
  ctx.lineWidth = 1.7;
  ctx.stroke();

  ctx.lineTo(xMap(psd.length - 1), h - pad.b);
  ctx.lineTo(xMap(0), h - pad.b);
  ctx.closePath();
  ctx.fillStyle = "rgba(56, 189, 248, 0.14)";
  ctx.fill();

  // CFAR candidate markers (green diamonds).
  (data.cfar_detections || []).forEach((d) => {
    const x = xMap(d.bin_index);
    const y = yMap(d.peak_db);
    ctx.fillStyle = "#22c55e";
    ctx.beginPath();
    ctx.moveTo(x, y - 6);
    ctx.lineTo(x + 5, y);
    ctx.lineTo(x, y + 6);
    ctx.lineTo(x - 5, y);
    ctx.closePath();
    ctx.fill();
  });

  // Spur markers (red inverted triangles).
  (data.spurs || []).forEach((s) => {
    const x = xMap(s.bin_index);
    const y = yMap(s.power_db) - 8;
    ctx.fillStyle = "#f43f5e";
    ctx.beginPath();
    ctx.moveTo(x, y + 6);
    ctx.lineTo(x - 4.5, y - 3);
    ctx.lineTo(x + 4.5, y - 3);
    ctx.closePath();
    ctx.fill();
  });

  // Optional hover crosshair.
  if (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < psd.length) {
    const x = xMap(hoverIdx);
    const y = yMap(psd[hoverIdx]);
    ctx.strokeStyle = "rgba(226, 232, 240, 0.45)";
    ctx.beginPath();
    ctx.moveTo(x, pad.t);
    ctx.lineTo(x, h - pad.b);
    ctx.stroke();
    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.arc(x, y, 3.5, 0, Math.PI * 2);
    ctx.fill();
    $("spec-cursor-readout").textContent =
      `f = ${freqs[hoverIdx].toFixed(4)} MHz | PSD = ${psd[hoverIdx].toFixed(2)} dB | ` +
      `CFAR thr = ${(thr[hoverIdx] ?? 0).toFixed(2)} dB`;
  }
}

/* ==================== TAB 2: GAP-AWARE WATERFALL ==================== */

async function loadWaterfall() {
  if (!state.activeSessionId) return;
  const fft = $("wf-fft").value || "256";
  const rmDc = $("wf-remove-dc").checked ? "1" : "0";
  const data = await apiJson(
    `/api/session/${encodeURIComponent(state.activeSessionId)}/waterfall?fft_size=${fft}&remove_dc=${rmDc}`
  );
  state.waterfall = data;

  const notice = $("wf-non-iq-notice");
  const content = $("wf-iq-content");
  if (!data.iq_available) {
    content.classList.add("hidden");
    notice.classList.remove("hidden");
    notice.innerHTML = `<strong>Waterfall unavailable for telemetry-only session (${escHtml(data.session_kind)}).</strong> ${escHtml(data.reason)}`;
    return;
  }

  notice.classList.add("hidden");
  content.classList.remove("hidden");

  const banner = $("wf-continuity-banner");
  banner.textContent = data.continuity_honesty_note;
  banner.className = `continuity-banner ${data.has_discontinuities ? "warn" : "ok"}`;

  renderKpis("wf-kpis", [
    { label: "Continuity Mode", value: data.has_discontinuities ? "Discontinuous" : "Continuous", sub: `${data.burst_count} burst(s), ${data.gap_count} gap(s)` },
    { label: "Capture Total", value: `${fmtNum(data.total_capture_us / 1000, 2)} ms`, sub: `${data.total_capture_us} us` },
    { label: "Gap Total", value: `${fmtNum(data.total_gap_us / 1000, 2)} ms`, sub: `${data.total_gap_us} us` },
    { label: "Duty Cycle (eta)", value: `${fmtNum((data.capture_duty_cycle || 0) * 100, 2)}%`, sub: `Span ${fmtNum(data.total_span_us / 1000, 2)} ms` },
    { label: "Power Range", value: `${fmtNum(data.min_db, 1)} .. ${fmtNum(data.max_db, 1)} dB`, sub: `Median ${fmtNum(data.median_db, 1)} dB` },
  ]);

  $("wf-range-readout").textContent = `Center ${fmtNum(data.center_freq_mhz, 2)} MHz | Scale ${fmtNum(data.min_db, 1)}..${fmtNum(data.max_db, 1)} dB`;
  drawWaterfallCanvas(data);

  const tbody = $("table-wf-bursts").querySelector("tbody");
  const burstSegs = (data.segments || []).filter((s) => s.kind === "burst");
  tbody.innerHTML = burstSegs
    .map(
      (s) =>
        `<tr><td>${s.burst_index}</td><td>${s.seq}</td><td>${s.start_us}</td><td>${s.capture_us}</td>` +
        `<td>${s.gap_us_before > 0 ? `<span class="badge badge-warn">+${s.gap_us_before}</span>` : "0"}</td>` +
        `<td>${s.sample_count}</td><td>${s.frame_count}</td>` +
        `<td><span class="badge ${s.crc32_ok ? "badge-ok" : "badge-err"}">${escHtml(s.crc32)}</span></td></tr>`
    )
    .join("");
}

function drawWaterfallCanvas(data) {
  const canvas = $("canvas-waterfall");
  const rows = data.rows || [];
  const gapRows = rows.filter((r) => r.type === "gap").length;
  const specRows = rows.length - gapRows;
  const gapPx = 26;
  const pad = { l: 84, r: 58, t: 16, b: 36 };
  const targetH = Math.max(280, Math.min(540, pad.t + pad.b + specRows * 5 + gapRows * gapPx));
  const { ctx, w, h } = setupCanvas(canvas, targetH);

  ctx.fillStyle = "#070b11";
  ctx.fillRect(0, 0, w, h);

  const freqs = data.freqs_mhz || [];
  const nBins = freqs.length;
  if (!rows.length || !nBins) return;

  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;
  const totalGapPx = gapRows * gapPx;
  const rowH = Math.max(2, (ph - totalGapPx) / Math.max(1, specRows));

  const stops = COLORMAPS[$("wf-cmap").value] || COLORMAPS.viridis;
  const loDb = Math.max(data.min_db, data.median_db - 12);
  const hiDb = Math.max(loDb + 5, data.max_db);
  const binW = pw / nBins;

  let curY = pad.t;
  let lastBurstLabel = -1;
  ctx.font = "11px ui-monospace, monospace";

  rows.forEach((row) => {
    if (row.type === "gap") {
      // Distinct hatched band for explicit inter-burst discontinuities.
      ctx.save();
      ctx.fillStyle = "#1f1722";
      ctx.fillRect(pad.l, curY, pw, gapPx);
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let x = pad.l - gapPx; x < pad.l + pw; x += 12) {
        ctx.moveTo(Math.max(pad.l, x), curY + gapPx);
        ctx.lineTo(Math.min(pad.l + pw, x + gapPx), curY);
      }
      ctx.stroke();
      ctx.strokeStyle = "#f59e0b";
      ctx.strokeRect(pad.l, curY + 0.5, pw, gapPx - 1);

      // Left gutter marker.
      ctx.fillStyle = "#f59e0b";
      ctx.fillRect(8, curY + 4, 6, gapPx - 8);
      ctx.fillStyle = "#fcd34d";
      ctx.fillText("GAP", 18, curY + 16);

      // Center pill label.
      const lbl = row.label || `GAP +${(row.duration_us / 1000).toFixed(2)} ms`;
      const tw = ctx.measureText(lbl).width + 16;
      const bx = pad.l + (pw - tw) / 2;
      ctx.fillStyle = "rgba(11, 16, 24, 0.92)";
      ctx.fillRect(bx, curY + 3, tw, gapPx - 6);
      ctx.fillStyle = "#fde68a";
      ctx.fillText(lbl, bx + 8, curY + 16);
      ctx.restore();
      curY += gapPx;
    } else {
      const p = row.power_db;
      for (let b = 0; b < nBins; b++) {
        const norm = (p[b] - loDb) / (hiDb - loDb);
        const [r, g, bl] = lerpRgb(stops, norm);
        ctx.fillStyle = `rgb(${r},${g},${bl})`;
        ctx.fillRect(pad.l + b * binW, curY, Math.ceil(binW + 0.5), Math.ceil(rowH + 0.4));
      }
      // Left gutter active burst indicator.
      ctx.fillStyle = "#22c55e";
      ctx.fillRect(8, curY, 6, Math.ceil(rowH + 0.4));
      if (row.burst_index !== lastBurstLabel) {
        lastBurstLabel = row.burst_index;
        ctx.fillStyle = "#93c5fd";
        ctx.fillText(`B${row.burst_index} ${(row.time_us / 1000).toFixed(1)}ms`, 18, curY + Math.max(10, rowH));
      }
      curY += rowH;
    }
  });

  // Frequency axis labels.
  ctx.fillStyle = "#8ea3bf";
  for (let i = 0; i <= 6; i++) {
    const idx = Math.round(((nBins - 1) * i) / 6);
    const x = pad.l + (idx / Math.max(1, nBins - 1)) * pw;
    ctx.fillText(`${freqs[idx].toFixed(2)}`, x - 18, h - 14);
  }
  ctx.fillText("Frequency (MHz)", pad.l + pw / 2 - 48, h - 2);

  // Right colorbar.
  const cbX = w - pad.r + 14;
  const cbW = 12;
  for (let y = 0; y < ph; y++) {
    const norm = 1 - y / Math.max(1, ph);
    const [r, g, bl] = lerpRgb(stops, norm);
    ctx.fillStyle = `rgb(${r},${g},${bl})`;
    ctx.fillRect(cbX, pad.t + y, cbW, 1.5);
  }
  ctx.fillStyle = "#8ea3bf";
  ctx.fillText(`${hiDb.toFixed(0)}`, cbX + 16, pad.t + 10);
  ctx.fillText(`${loDb.toFixed(0)}`, cbX + 16, pad.t + ph);
}

/* ==================== TAB 3: IQ EXPLORER ==================== */

async function loadIq() {
  if (!state.activeSessionId) return;
  const burst = $("iq-burst").value || "0";
  const data = await apiJson(
    `/api/session/${encodeURIComponent(state.activeSessionId)}/iq?burst=${encodeURIComponent(burst)}`
  );
  state.iq = data;

  const notice = $("iq-non-iq-notice");
  const content = $("iq-content");
  if (!data.iq_available) {
    content.classList.add("hidden");
    notice.classList.remove("hidden");
    notice.innerHTML = `<strong>IQ Explorer unavailable for telemetry-only session (${escHtml(data.session_kind)}).</strong> ${escHtml(data.reason)}`;
    return;
  }

  notice.classList.add("hidden");
  content.classList.remove("hidden");
  const m = data.metrics;
  renderKpis("iq-kpis", [
    { label: "DC Offset |DC|", value: `${fmtNum(m.dc_offset_mag, 2)} LSB`, sub: `I=${fmtNum(m.i_mean, 2)} Q=${fmtNum(m.q_mean, 2)}` },
    { label: "Clipping", value: `${fmtNum(m.clipping_pct, 3)}%`, sub: `${m.clipped_samples}/${data.sample_count} (HR ${fmtNum(m.headroom_db, 1)} dB)` },
    { label: "RMS / Peak", value: `${fmtNum(m.rms_mag, 2)} / ${fmtNum(m.peak_mag, 1)}`, sub: `PAPR ${fmtNum(m.papr_db, 2)} dB` },
    { label: "I/Q Gain Imb", value: `${fmtNum(m.iq_gain_imbalance_db, 3)} dB`, sub: `Quad err ${fmtNum(m.iq_quadrature_error_deg, 2)} deg` },
    { label: "Image Rejection", value: `${fmtNum(m.image_rejection_est_db, 1)} dB`, sub: `Inst freq ${fmtNum(m.mean_inst_freq_hz / 1000, 1)} kHz` },
    { label: "CRC32", value: data.crc32, sub: data.crc32_ok ? "Verified" : "MISMATCH" },
  ]);

  drawIqTimeCanvas(data.time_trace);
  drawIqConstellationCanvas(data.constellation_points, m);
  drawHistogramCanvas("canvas-iq-amp", data.amplitude_histogram.bin_edges, data.amplitude_histogram.counts, "#38bdf8", "Amplitude (LSB)");
  drawHistogramCanvas("canvas-iq-phase", data.phase_histogram.bin_edges_deg, data.phase_histogram.counts, "#a78bfa", "Phase (deg)");
}

function drawIqTimeCanvas(tr) {
  const canvas = $("canvas-iq-time");
  const { ctx, w, h } = setupCanvas(canvas, 240);
  const pad = { l: 46, r: 14, t: 14, b: 28 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  ctx.fillStyle = "#070b11";
  ctx.fillRect(0, 0, w, h);

  const iArr = tr.i || [];
  const qArr = tr.q || [];
  if (!iArr.length) return;
  const peak = Math.max(10, ...iArr.map(Math.abs), ...qArr.map(Math.abs));
  const xMap = (k) => pad.l + (k / Math.max(1, iArr.length - 1)) * pw;
  const yMap = (v) => pad.t + ph / 2 - (v / (peak * 1.1)) * (ph / 2);

  ctx.strokeStyle = "#1b283c";
  ctx.beginPath();
  ctx.moveTo(pad.l, yMap(0));
  ctx.lineTo(w - pad.r, yMap(0));
  ctx.stroke();

  const drawTrace = (arr, color) => {
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    arr.forEach((v, k) => {
      const x = xMap(k);
      const y = yMap(v);
      if (k === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  };
  drawTrace(iArr, "#38bdf8");
  drawTrace(qArr, "#f59e0b");

  ctx.fillStyle = "#8ea3bf";
  ctx.font = "11px ui-monospace, monospace";
  ctx.fillText(`+${peak.toFixed(0)}`, 6, pad.t + 10);
  ctx.fillText("0", 20, yMap(0) + 4);
  ctx.fillText(`-${peak.toFixed(0)}`, 6, h - pad.b);
  const lastUs = (tr.time_us || [0])[tr.time_us.length - 1] || 0;
  ctx.fillText(`0 us`, pad.l, h - 8);
  ctx.fillText(`${lastUs.toFixed(1)} us`, w - pad.r - 58, h - 8);
}

function drawIqConstellationCanvas(pts, m) {
  const canvas = $("canvas-iq-const");
  const { ctx, w, h } = setupCanvas(canvas, 240);
  ctx.fillStyle = "#070b11";
  ctx.fillRect(0, 0, w, h);

  const cx = w / 2;
  const cy = h / 2;
  const rad = Math.min(w, h) * 0.41;
  const scale = Math.max(16, m.peak_mag || 64);

  // Rings & axes.
  ctx.strokeStyle = "#1b283c";
  ctx.lineWidth = 1;
  [0.5, 1.0].forEach((frac) => {
    ctx.beginPath();
    ctx.arc(cx, cy, rad * frac, 0, Math.PI * 2);
    ctx.stroke();
  });
  ctx.beginPath();
  ctx.moveTo(cx - rad - 10, cy);
  ctx.lineTo(cx + rad + 10, cy);
  ctx.moveTo(cx, cy - rad - 10);
  ctx.lineTo(cx, cy + rad + 10);
  ctx.stroke();

  ctx.fillStyle = "rgba(56, 189, 248, 0.72)";
  (pts || []).forEach(([iv, qv]) => {
    const x = cx + (iv / scale) * rad;
    const y = cy - (qv / scale) * rad;
    ctx.fillRect(x - 1.5, y - 1.5, 3, 3);
  });

  // DC centroid crosshair.
  const dcx = cx + (m.i_mean / scale) * rad;
  const dcy = cy - (m.q_mean / scale) * rad;
  ctx.strokeStyle = "#f43f5e";
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  ctx.moveTo(dcx - 6, dcy);
  ctx.lineTo(dcx + 6, dcy);
  ctx.moveTo(dcx, dcy - 6);
  ctx.lineTo(dcx, dcy + 6);
  ctx.stroke();

  ctx.fillStyle = "#8ea3bf";
  ctx.font = "11px ui-monospace, monospace";
  ctx.fillText(`+I (${scale.toFixed(0)})`, cx + rad - 24, cy - 5);
  ctx.fillText("+Q", cx + 6, cy - rad + 4);
}

function drawHistogramCanvas(canvasId, edges, counts, color, xLabel) {
  const canvas = $(canvasId);
  const { ctx, w, h } = setupCanvas(canvas, 220);
  const pad = { l: 44, r: 14, t: 14, b: 32 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  ctx.fillStyle = "#070b11";
  ctx.fillRect(0, 0, w, h);

  if (!counts || !counts.length) return;
  const maxC = Math.max(1, ...counts);
  const bw = pw / counts.length;

  ctx.fillStyle = color;
  counts.forEach((c, i) => {
    const bh = (c / maxC) * ph;
    ctx.fillRect(pad.l + i * bw + 1, pad.t + ph - bh, Math.max(1, bw - 2), bh);
  });

  ctx.fillStyle = "#8ea3bf";
  ctx.font = "11px ui-monospace, monospace";
  ctx.fillText(`${maxC}`, 6, pad.t + 10);
  ctx.fillText("0", 24, pad.t + ph);
  ctx.fillText(`${edges[0]}`, pad.l, h - 12);
  ctx.fillText(`${edges[edges.length - 1]}`, w - pad.r - 36, h - 12);
  ctx.fillText(xLabel, pad.l + pw / 2 - 42, h - 2);
}

/* ==================== TAB 4: CELLULAR (WP3 HARDENED + ASYNC JOB QUEUE + DISK REUSE) ==================== */

function setCellJobStatus(msg, isWarn = false) {
  const el = $("cell-job-status");
  if (!el) return;
  if (!msg) {
    el.classList.add("hidden");
    return;
  }
  el.textContent = msg;
  el.className = `cfo-note-banner${isWarn ? " confounded" : ""}`;
  el.classList.remove("hidden");
}

async function pollDecodeJob(jobId) {
  const deadline = Date.now() + 180000;
  while (Date.now() < deadline) {
    if (state.activeDecodeJobId !== jobId) return null;
    const doc = await apiJson(`/api/jobs/${encodeURIComponent(jobId)}`);
    if (doc.queue) renderUiDecodeQueueBadge(doc.queue);
    const st = doc.status;
    if (st === "completed") {
      setCellJobStatus(
        `Async decode job ${jobId} completed in ${fmtNum(doc.job && doc.job.elapsed_ms, 1)} ms ` +
        `(UI queue: ${doc.queue.pending_count}/${doc.queue.max_pending}, max_workers=${doc.queue.max_workers}).`,
        false
      );
      return doc.job ? doc.job.result : null;
    }
    if (st === "failed") {
      throw new Error((doc.job && doc.job.error) || `Decode job ${jobId} failed`);
    }
    setCellJobStatus(
      `Async decode job ${jobId} is ${st} (single-worker queue: pending=${doc.queue.pending_count}/${doc.queue.max_pending}, active=${doc.queue.active_count})...`,
      false
    );
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Timed out waiting for async decode job ${jobId}`);
}

async function loadCellular(forcePost) {
  if (!state.activeSessionId) return;
  const standard = $("cell-standard").value;
  const maxCfo = Number($("cell-cfo").value);
  const decimator = $("cell-decimator").value;
  const removeDc = $("cell-remove-dc").checked;
  const notchSpurs = $("cell-notch-spurs").checked;
  const targetMotion = $("cell-target-motion").value;

  const btn = $("btn-cell-decode");
  btn.disabled = true;
  btn.textContent = forcePost ? "Queuing Decode..." : "Loading...";
  try {
    let data;
    const base = `/api/session/${encodeURIComponent(state.activeSessionId)}/cellular`;
    if (forcePost) {
      const resp = await fetch(`${base}?async=1`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          standard,
          max_cfo_hz: maxCfo,
          decimator,
          remove_dc: removeDc,
          notch_spurs: notchSpurs,
          target_motion: targetMotion,
        }),
      });
      const payload = await resp.json();
      if (payload.queue) renderUiDecodeQueueBadge(payload.queue);
      if (resp.status === 429) {
        setCellJobStatus(
          `Decode queue busy (HTTP 429): ${payload.error || "max pending reached"}. Retry after active job completes.`,
          true
        );
        throw new Error(payload.error || "Decode queue full (HTTP 429)");
      }
      if (!resp.ok) {
        throw new Error(payload.error || `HTTP ${resp.status}`);
      }
      if (resp.status === 202 && payload.job_id) {
        state.activeDecodeJobId = payload.job_id;
        btn.textContent = `Running ${payload.job_id}...`;
        setCellJobStatus(
          `Accepted async job ${payload.job_id} (HTTP 202, queue ${payload.queue.pending_count}/${payload.queue.max_pending})...`,
          false
        );
        data = await pollDecodeJob(payload.job_id);
        if (!data) return;
      } else {
        data = payload;
      }
    } else {
      setCellJobStatus("");
      const params = new URLSearchParams({
        standard,
        max_cfo_hz: String(maxCfo),
        decimator,
        remove_dc: removeDc ? "1" : "0",
        notch_spurs: notchSpurs ? "1" : "0",
        target_motion: targetMotion,
      });
      data = await apiJson(`${base}?${params.toString()}`);
      if (data.reused_from_disk) {
        setCellJobStatus(
          `Zero-CPU disk reuse: loaded pre-decoded cellular summary from ${data.predecoded_source || "disk"} ` +
          `(${fmtNum(data.elapsed_ms, 2)} ms` +
          (data.partial_predecoded ? `, ${data.pending_segments} segment(s) still decoding` : "") +
          `).`,
          false
        );
      }
    }
    state.cellular = data;
    renderCellular(data);
  } finally {
    btn.disabled = false;
    btn.textContent = "Run On-Demand Decode";
  }
}

function renderCellular(data) {
  const notice = $("cell-non-iq-notice");
  const content = $("cell-content");
  if (!data.iq_available) {
    content.classList.add("hidden");
    notice.classList.remove("hidden");
    notice.innerHTML = `<strong>Cellular decode not applicable (${escHtml(data.verdict)}).</strong> ${escHtml(data.reason)}`;
    return;
  }

  notice.classList.add("hidden");
  content.classList.remove("hidden");

  const s = data.summary || {};
  const cons = (data.consensus && data.consensus.primary) || null;
  const cfoDecomp = data.cfo_decomposition || {};

  const banner = $("cell-verdict-banner");
  const diskTag = data.reused_from_disk ? " [reused from disk, 0 DSP CPU]" : "";
  if (data.verdict === "decoded") {
    banner.className = "continuity-banner ok";
    const consStr = cons && cons.consensus_locked
      ? `Consensus ${String(cons.rat || "").toUpperCase()} PCI ${cons.consensus_pci} (${cons.pci_votes}/${cons.detected_bursts} votes, MIB=${cons.consensus_mib_valid ? "VALID" : "partial"})`
      : "Single-burst / unlocked consensus";
    banner.textContent =
      `Decoded ${s.decoded_bursts}/${s.burst_count} burst(s): ${(s.unique_pcis || []).join(", ")} | ` +
      `${consStr} | no_indoor_decode on ${s.no_decode_bursts} burst(s) (${fmtNum(data.elapsed_ms, 1)} ms)${diskTag}.`;
  } else {
    banner.className = "continuity-banner warn";
    banner.textContent =
      `Honest Verdict: no_indoor_decode across all ${s.burst_count} burst(s) ` +
      `(${data.parameters.decimator.toUpperCase()}, notches=${s.total_notches_applied ?? 0}, ` +
      `+/-${fmtNum(data.parameters.max_cfo_hz / 1000, 1)} kHz CFO search, ${fmtNum(data.elapsed_ms, 1)} ms)${diskTag}.`;
  }

  const cfoBanner = $("cell-cfo-attribution-note");
  const cfoValid = Boolean(cfoDecomp.xtal_attribution_valid);
  cfoBanner.className = `cfo-note-banner${cfoValid ? "" : " confounded"}`;
  cfoBanner.textContent =
    `CFO Attribution (rx_xtal_vs_center_vs_doppler): ${data.rx_xtal_vs_center_vs_doppler || s.rx_xtal_vs_center_vs_doppler || "n/a"}`;

  const portsText = (s.tx_ports_detected && s.tx_ports_detected.length)
    ? s.tx_ports_detected.map((p) => `${p}-TX`).join(", ")
    : "n/a";
  const consLabel = cons && cons.consensus_locked
    ? `${String(cons.rat || "").toUpperCase()} PCI ${cons.consensus_pci}`
    : "Unlocked";
  const consSub = cons && cons.consensus_locked
    ? `${cons.pci_votes}/${cons.total_bursts} bursts | MIB ${cons.consensus_mib_valid ? "consensus OK" : "no consensus"}`
    : `${s.decoded_bursts || 0}/${s.burst_count || 0} decoded`;

  renderKpis("cell-kpis", [
    { label: "Overall Verdict", value: data.verdict, sub: `${s.decoded_bursts} decoded / ${s.no_decode_bursts} no_decode` },
    { label: "Multi-Burst Consensus", value: consLabel, sub: consSub },
    { label: "TX Ports", value: portsText, sub: `Unique: ${(s.unique_pcis || []).join(", ") || "None"}` },
    {
      label: "Spur Notches",
      value: String(s.total_notches_applied ?? 0),
      sub: `Max supp ${fmtNum(s.max_spur_suppression_db, 1)} dB (${data.parameters.notch_spurs ? "ON" : "OFF"})`,
    },
    {
      label: "Apparent CFO / ppm",
      value: s.median_apparent_cfo_hz !== null && s.median_apparent_cfo_hz !== undefined
        ? `${fmtNum(s.median_apparent_cfo_hz, 1)} Hz`
        : "n/a",
      sub: s.median_apparent_ppm !== null && s.median_apparent_ppm !== undefined
        ? `${fmtNum(s.median_apparent_ppm, 3)} ppm (${data.parameters.target_motion})`
        : `Max CFO +/-${fmtNum(data.parameters.max_cfo_hz / 1000, 0)} kHz`,
    },
    {
      label: "WP3 Preproc",
      value: data.parameters.decimator.toUpperCase(),
      sub: `DC: ${data.parameters.remove_dc ? "ON" : "OFF"} | Notch: ${data.parameters.notch_spurs ? "ON" : "OFF"}`,
    },
  ]);

  const tbody = $("table-cellular").querySelector("tbody");
  tbody.innerHTML = (data.bursts || [])
    .map((r) => {
      const bwText = r.bw_mhz !== null ? `${r.bw_mhz} MHz` : (r.scs_common_khz ? `${r.scs_common_khz} kHz SCS` : "—");
      const portsCell = r.tx_ports !== null && r.tx_ports !== undefined
        ? `${r.tx_ports}-TX${r.pbch_equalizer ? " (" + r.pbch_equalizer.replace("crs_", "") + ")" : ""}`
        : (r.pbch_equalizer ? r.pbch_equalizer : "—");
      const notchCell = (r.notches_applied || 0) > 0
        ? `${r.notches_applied} (${fmtNum(r.spur_suppression_db, 1)} dB)`
        : "0";
      const decomp = r.cfo_decomposition || {};
      const attrBadge = r.apparent_cfo_hz === null || r.apparent_cfo_hz === undefined
        ? `<span class="badge badge-muted">N/A</span>`
        : (decomp.xtal_attribution_valid
            ? `<span class="badge badge-ok" title="${escHtml(r.rx_xtal_vs_center_vs_doppler)}">XTAL cand.</span>`
            : `<span class="badge badge-warn" title="${escHtml(r.rx_xtal_vs_center_vs_doppler)}">CONFOUNDED</span>`);
      const badgeCls = r.verdict === "no_indoor_decode" ? "badge-warn" : "badge-ok";
      return (
        `<tr><td>${r.burst_index}</td><td>${r.ts_us}</td><td>${r.gap_us}</td><td>${fmtNum(r.center_freq_mhz, 2)}</td>` +
        `<td>${escHtml(r.standard)}</td><td>${r.pci !== null ? r.pci : "—"}</td>` +
        `<td>${r.sfn !== null ? r.sfn : "—"}</td><td>${escHtml(bwText)}</td>` +
        `<td>${escHtml(portsCell)}</td><td>${escHtml(notchCell)}</td>` +
        `<td>${r.apparent_cfo_hz !== null && r.apparent_cfo_hz !== undefined ? fmtNum(r.apparent_cfo_hz, 1) : "—"}</td>` +
        `<td>${r.apparent_ppm !== null && r.apparent_ppm !== undefined ? fmtNum(r.apparent_ppm, 3) : "—"}</td>` +
        `<td>${attrBadge}</td>` +
        `<td>${fmtNum(r.spectrum_snr_db, 1)}</td><td>${escHtml(r.pss_status)}</td>` +
        `<td>${escHtml(r.sss_status)}</td><td>${escHtml(r.mib_status)}</td>` +
        `<td><span class="badge ${badgeCls}">${escHtml(r.verdict)}</span></td></tr>`
      );
    })
    .join("");
  $("cell-honesty-note").textContent = data.honesty_note || "";
}

/* ==================== TAB 5: SKY EPHEMERIS ==================== */

async function loadSky(useCustomTle = false) {
  const lat = Number($("sky-lat").value);
  const lon = Number($("sky-lon").value);
  const alt = Number($("sky-alt").value);
  const hours = Number($("sky-hours").value);
  const minEl = Number($("sky-min-el").value);
  const propagator = ($("sky-propagator") && $("sky-propagator").value) || "sgp4";
  const freqRaw = $("sky-freq").value.trim();
  const customTle = $("sky-custom-tle").value.trim();

  let data;
  if (useCustomTle && customTle) {
    state.customTleActive = true;
    data = await apiJson("/api/sky/passes", {
      method: "POST",
      body: JSON.stringify({
        lat,
        lon,
        alt_m: alt,
        hours,
        min_el: minEl,
        propagator,
        freq_mhz: freqRaw ? Number(freqRaw) : null,
        tle_text: customTle,
      }),
    });
  } else {
    state.customTleActive = false;
    const params = new URLSearchParams({
      lat: String(lat),
      lon: String(lon),
      alt_m: String(alt),
      hours: String(hours),
      min_el: String(minEl),
      propagator,
    });
    if (freqRaw) params.set("freq_mhz", freqRaw);
    data = await apiJson(`/api/sky/passes?${params.toString()}`);
  }
  state.sky = data;
  state.selectedPassId = data.passes && data.passes.length ? data.passes[0].pass_id : null;
  renderSky(data);
}

function renderSky(data) {
  const obs = data.observer || {};
  const passes = data.passes || [];
  const selected = passes.find((p) => p.pass_id === state.selectedPassId) || passes[0] || null;
  if (selected) state.selectedPassId = selected.pass_id;

  const stale = data.tle_staleness || null;
  const staleBanner = $("sky-staleness-banner");
  if (staleBanner) {
    if (stale) {
      const cls = stale.status === "fresh" ? "ok" : (stale.status === "aging" ? "warn" : "err");
      staleBanner.className = `continuity-banner ${cls}`;
      staleBanner.textContent =
        `TLE Staleness Guard [${String(stale.status || "unknown").toUpperCase()} | ` +
        `max age ${fmtNum(stale.max_age_hours, 1)} h; fresh=${stale.counts?.fresh ?? 0}, ` +
        `aging=${stale.counts?.aging ?? 0}, stale=${stale.counts?.stale ?? 0}]: ${stale.guidance || ""}`;
      staleBanner.classList.remove("hidden");
    } else {
      staleBanner.classList.add("hidden");
    }
  }

  renderKpis("sky-kpis", [
    { label: "Observer", value: `${obs.name || "Custom"}`, sub: `${fmtNum(obs.lat, 4)} N, ${fmtNum(obs.lon, 4)} E (${obs.alt_m} m)` },
    { label: "Catalog Satellites", value: String((data.catalog || []).length), sub: data.propagator },
    {
      label: "TLE Freshness",
      value: stale ? String(stale.status || "unknown").toUpperCase() : "n/a",
      sub: stale ? `Max age ${fmtNum(stale.max_age_hours, 1)} h (<24h fresh, >72h stale)` : "",
    },
    { label: "Predicted Passes", value: String(data.pass_count || 0), sub: `Next ${data.hours} h (El >= ${data.min_elevation_deg} deg)` },
    {
      label: "Selected Max El",
      value: selected ? `${fmtNum(selected.max_elevation_deg, 1)} deg` : "None",
      sub: selected ? `${selected.satellite} (${fmtNum(selected.freq_mhz, 3)} MHz)` : "No visible passes",
    },
    {
      label: "Doppler Span",
      value: selected ? `${fmtNum(selected.doppler_span_hz / 1000, 2)} kHz` : "n/a",
      sub: selected ? `+${fmtNum(selected.max_doppler_hz / 1000, 2)} / ${fmtNum(selected.min_doppler_hz / 1000, 2)} kHz` : "",
    },
  ]);

  if (selected && selected.track && selected.track.length >= 3) {
    const sampleIdx = Math.max(1, Math.floor(selected.track.length / 4));
    const pt = selected.track[sampleIdx];
    if ($("attr-freq-mhz") && !$("attr-freq-mhz").dataset.userEdited) {
      $("attr-freq-mhz").value = fmtNum(selected.freq_mhz, 3, "137.100");
    }
    if ($("attr-obs-time") && !$("attr-obs-time").dataset.userEdited) {
      $("attr-obs-time").value = pt.t_utc;
    }
  }

  drawSkyplotSvg(data.current_positions || [], selected);
  drawDopplerCanvas(selected);

  const tbody = $("table-sky-passes").querySelector("tbody");
  tbody.innerHTML = passes.length
    ? passes
        .map((p) => {
          const stStatus = p.tle_staleness_status || (p.tle_staleness && p.tle_staleness.status) || "unknown";
          const stBadgeCls = stStatus === "fresh" ? "badge-ok" : (stStatus === "aging" ? "badge-warn" : "badge-err");
          const stAge = p.tle_age_hours !== null && p.tle_age_hours !== undefined ? `${fmtNum(p.tle_age_hours, 1)}h` : "";
          return (
            `<tr class="clickable-row ${selected && p.pass_id === selected.pass_id ? "selected-row" : ""}" data-pass-id="${escHtml(p.pass_id)}">` +
            `<td>${escHtml(p.satellite)}</td>` +
            `<td>${escHtml(p.band_label)} (${fmtNum(p.freq_mhz, 3)})</td>` +
            `<td>${escHtml(p.aos_utc.slice(11, 19))} (${fmtNum(p.aos_az_deg, 0)}&deg;)</td>` +
            `<td>${escHtml(p.tca_utc.slice(11, 19))} (${fmtNum(p.tca_az_deg, 0)}&deg;)</td>` +
            `<td>${escHtml(p.los_utc.slice(11, 19))} (${fmtNum(p.los_az_deg, 0)}&deg;)</td>` +
            `<td>${fmtNum(p.duration_s, 0)}</td>` +
            `<td>${fmtNum(p.max_elevation_deg, 1)}</td>` +
            `<td>${fmtNum(p.doppler_span_hz / 1000, 2)}</td>` +
            `<td><span class="badge ${stBadgeCls}">${escHtml(stStatus.toUpperCase())} ${escHtml(stAge)}</span></td></tr>`
          );
        })
        .join("")
    : `<tr><td colspan="9" class="muted">No passes above ${data.min_elevation_deg} deg in selected window.</td></tr>`;

  tbody.querySelectorAll("tr[data-pass-id]").forEach((tr) => {
    tr.addEventListener("click", () => {
      state.selectedPassId = tr.dataset.passId;
      if ($("attr-freq-mhz")) delete $("attr-freq-mhz").dataset.userEdited;
      if ($("attr-obs-time")) delete $("attr-obs-time").dataset.userEdited;
      renderSky(state.sky);
    });
  });
}

async function runSkySignalAttribution() {
  const resultEl = $("sky-attribute-result");
  const freqMhz = Number($("attr-freq-mhz").value);
  const cfoHz = Number($("attr-cfo-hz").value);
  const obsTime = ($("attr-obs-time").value || "").trim();
  const rateRaw = ($("attr-doppler-rate").value || "").trim();
  const rxUnc = Number($("attr-xtal-unc").value);
  const lat = Number($("sky-lat").value);
  const lon = Number($("sky-lon").value);
  const alt = Number($("sky-alt").value);
  const propagator = ($("sky-propagator") && $("sky-propagator").value) || "sgp4";

  const payload = {
    observed_freq_mhz: freqMhz,
    observed_cfo_hz: cfoHz,
    obs_time_utc: obsTime || null,
    rx_xtal_uncertainty_hz: rxUnc,
    lat,
    lon,
    alt_m: alt,
    propagator,
  };
  if (rateRaw !== "") {
    payload.observed_doppler_rate_hz_s = Number(rateRaw);
  }
  if (state.sky && Array.isArray(state.sky.passes) && state.sky.passes.length) {
    payload.passes = state.sky.passes;
  }

  try {
    const res = await apiJson("/api/sky/attribute", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    resultEl.classList.remove("hidden", "confounded");
    if (!res.attributed) {
      resultEl.classList.add("confounded");
    }
    const badge = res.attributed ? `ATTRIBUTED (${res.confidence})` : `REJECTED / FAIL-CLOSED (${res.verdict})`;
    const warnStr = (res.warnings && res.warnings.length) ? ` | Warnings: ${res.warnings.join("; ")}` : "";
    resultEl.textContent = `[${badge}] ${res.explanation || ""}${warnStr}`;
  } catch (err) {
    resultEl.classList.remove("hidden");
    resultEl.classList.add("confounded");
    resultEl.textContent = `Attribution check error: ${err.message}`;
  }
}

function drawSkyplotSvg(currentPositions, passObj) {
  const svg = $("svg-skyplot");
  const cx = 180;
  const cy = 180;
  const R = 148;
  const azElToXy = (azDeg, elDeg) => {
    const r = ((90 - Math.max(0, Math.min(90, elDeg))) / 90) * R;
    const rad = (azDeg * Math.PI) / 180;
    return [cx + r * Math.sin(rad), cy - r * Math.cos(rad)];
  };

  const parts = [];
  // Concentric elevation rings (0, 30, 60 deg).
  [0, 30, 60].forEach((el) => {
    const r = ((90 - el) / 90) * R;
    parts.push(`<circle cx="${cx}" cy="${cy}" r="${r.toFixed(1)}" fill="none" stroke="#22324a" stroke-width="1"/>`);
    if (el > 0) {
      parts.push(`<text x="${cx + 4}" y="${(cy - r + 11).toFixed(1)}" fill="#64748b" font-size="10" font-family="monospace">${el}&deg;</text>`);
    }
  });
  // Crosshairs & cardinal labels.
  parts.push(`<line x1="${cx - R}" y1="${cy}" x2="${cx + R}" y2="${cy}" stroke="#1c293d" stroke-width="1"/>`);
  parts.push(`<line x1="${cx}" y1="${cy - R}" x2="${cx}" y2="${cy + R}" stroke="#1c293d" stroke-width="1"/>`);
  parts.push(`<text x="${cx}" y="${cy - R - 8}" text-anchor="middle" fill="#cbd5e1" font-size="12" font-weight="700">N</text>`);
  parts.push(`<text x="${cx + R + 12}" y="${cy + 4}" text-anchor="middle" fill="#cbd5e1" font-size="12" font-weight="700">E</text>`);
  parts.push(`<text x="${cx}" y="${cy + R + 16}" text-anchor="middle" fill="#cbd5e1" font-size="12" font-weight="700">S</text>`);
  parts.push(`<text x="${cx - R - 12}" y="${cy + 4}" text-anchor="middle" fill="#cbd5e1" font-size="12" font-weight="700">W</text>`);

  // Currently visible satellites.
  currentPositions.forEach((pos) => {
    if (pos.el_deg >= 0) {
      const [x, y] = azElToXy(pos.az_deg, pos.el_deg);
      parts.push(`<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4" fill="#a78bfa" opacity="0.85"/>`);
      parts.push(`<text x="${(x + 6).toFixed(1)}" y="${(y - 4).toFixed(1)}" fill="#c4b5fd" font-size="9" font-family="monospace">${escHtml(pos.satellite.split(" ")[0])}</text>`);
    }
  });

  // Selected pass arc.
  if (passObj && passObj.track && passObj.track.length) {
    $("sky-selected-label").textContent = `${passObj.satellite} | Max El ${fmtNum(passObj.max_elevation_deg, 1)} deg`;
    const pts = passObj.track.map((pt) => azElToXy(pt.az_deg, pt.el_deg));
    const poly = pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    parts.push(`<polyline points="${poly}" fill="none" stroke="#38bdf8" stroke-width="2.5"/>`);

    const [ax, ay] = pts[0];
    const [lx, ly] = pts[pts.length - 1];
    const [tx, ty] = azElToXy(passObj.tca_az_deg, passObj.max_elevation_deg);
    parts.push(`<circle cx="${ax.toFixed(1)}" cy="${ay.toFixed(1)}" r="5.5" fill="#22c55e" stroke="#061018" stroke-width="1.5"/>`);
    parts.push(`<circle cx="${tx.toFixed(1)}" cy="${ty.toFixed(1)}" r="6" fill="#f59e0b" stroke="#061018" stroke-width="1.5"/>`);
    parts.push(`<rect x="${(lx - 4.5).toFixed(1)}" y="${(ly - 4.5).toFixed(1)}" width="9" height="9" fill="#ef4444" stroke="#061018" stroke-width="1.5"/>`);
  } else {
    $("sky-selected-label").textContent = "No pass selected";
  }

  svg.innerHTML = parts.join("");
}

function drawDopplerCanvas(passObj) {
  const canvas = $("canvas-doppler");
  const { ctx, w, h } = setupCanvas(canvas, 320);
  const pad = { l: 64, r: 20, t: 22, b: 38 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  ctx.fillStyle = "#070b11";
  ctx.fillRect(0, 0, w, h);

  if (!passObj || !passObj.track || !passObj.track.length) {
    ctx.fillStyle = "#8ea3bf";
    ctx.font = "13px sans-serif";
    ctx.fillText("No pass selected to plot Doppler curve.", pad.l, h / 2);
    return;
  }

  const tr = passObj.track;
  const maxT = Math.max(1, tr[tr.length - 1].t_offset_s);
  const maxAbsKhz = Math.max(0.5, ...tr.map((p) => Math.abs(p.doppler_hz) / 1000)) * 1.15;
  const xMap = (t) => pad.l + (t / maxT) * pw;
  const yMap = (khz) => pad.t + ph / 2 - (khz / maxAbsKhz) * (ph / 2);

  // Horizontal grid + 0 Hz dashed line.
  ctx.strokeStyle = "#1b283c";
  ctx.lineWidth = 1;
  ctx.font = "11px ui-monospace, monospace";
  ctx.fillStyle = "#8ea3bf";
  [-1, -0.5, 0, 0.5, 1].forEach((f) => {
    const val = f * maxAbsKhz;
    const y = yMap(val);
    ctx.save();
    if (f === 0) {
      ctx.strokeStyle = "#94a3b8";
      ctx.setLineDash([5, 4]);
    }
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(w - pad.r, y);
    ctx.stroke();
    ctx.restore();
    ctx.fillText(`${val >= 0 ? "+" : ""}${val.toFixed(1)} kHz`, 4, y + 4);
  });

  // Draw Doppler S-curve with green (+) and red (-) segments.
  for (let i = 1; i < tr.length; i++) {
    const x0 = xMap(tr[i - 1].t_offset_s);
    const y0 = yMap(tr[i - 1].doppler_hz / 1000);
    const x1 = xMap(tr[i].t_offset_s);
    const y1 = yMap(tr[i].doppler_hz / 1000);
    ctx.strokeStyle = tr[i].doppler_hz >= 0 ? "#22c55e" : "#ef4444";
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.stroke();
  }

  // TCA vertical marker.
  const tcaOff = Math.max(0, passObj.tca_offset_s - passObj.aos_offset_s);
  const tx = xMap(tcaOff);
  ctx.save();
  ctx.strokeStyle = "#f59e0b";
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(tx, pad.t);
  ctx.lineTo(tx, h - pad.b);
  ctx.stroke();
  ctx.restore();
  ctx.fillStyle = "#fcd34d";
  ctx.fillText("TCA", tx + 4, pad.t + 12);

  // X-axis ticks.
  ctx.fillStyle = "#8ea3bf";
  for (let i = 0; i <= 4; i++) {
    const ts = (maxT * i) / 4;
    ctx.fillText(`${ts.toFixed(0)}s`, xMap(ts) - 10, h - 14);
  }
  ctx.fillText("Elapsed Time Since AOS (s)", pad.l + pw / 2 - 76, h - 2);
  $("sky-doppler-readout").textContent =
    `${passObj.satellite} @ ${fmtNum(passObj.freq_mhz, 3)} MHz | AOS +${fmtNum(tr[0].doppler_hz / 1000, 2)} kHz -> LOS ${fmtNum(tr[tr.length - 1].doppler_hz / 1000, 2)} kHz`;
}

/* ==================== TAB 6: SESSIONS & WALK SURVEY REPLAY ==================== */

function renderSessionsList() {
  const container = $("sessions-list");
  const filtered = state.filteredSessions || state.sessions || [];
  const countEl = $("session-filter-count");
  if (countEl) {
    countEl.textContent = `${filtered.length} / ${state.totalSessionCount || state.sessions.length} shown`;
  }

  container.innerHTML = filtered.length
    ? filtered
        .map((s) => {
          const activeCls = s.id === state.activeSessionId ? "active" : "";
          const meta = s.has_iq
            ? `${s.burst_count} burst(s) | ${fmtNum((s.sample_rate_hz || 0) / 1e6, 2)} MS/s | ${s.band || fmtNum((s.center_freq_hz || 0) / 1e6, 2) + " MHz"}`
            : `${s.band || "Walk / Telemetry"} | ${s.source}`;
          const extraBadges = [];
          if (s.is_live) extraBadges.push(`<span class="badge badge-ok">LIVE: ${escHtml(s.live_state || "active")}</span>`);
          if (s.is_segmented) extraBadges.push(`<span class="badge badge-info">SEG ${escHtml(s.segment_count ?? s.segments_count ?? 0)}</span>`);
          if (s.decode_mode) extraBadges.push(`<span class="badge badge-muted">${escHtml(s.decode_mode)}</span>`);
          if (s.phase_mode) extraBadges.push(`<span class="badge badge-muted">phase:${escHtml(s.phase_mode)}</span>`);
          if (s.has_decoded_cells === true) extraBadges.push(`<span class="badge badge-info">DECODED (${s.decoded_bursts || 1})</span>`);
          const tags = (s.tags || [])
            .map((t) => `<span class="badge badge-muted">${escHtml(t)}</span>`)
            .join("");
          return (
            `<div class="session-item ${activeCls}" data-sid="${escHtml(s.id)}">` +
            `<div class="session-item-title">${escHtml(s.title)}</div>` +
            `<div class="session-item-meta">${escHtml(meta)}</div>` +
            `<div class="tag-row">${extraBadges.join("")}${tags}</div></div>`
          );
        })
        .join("")
    : `<p class="muted">No sessions match the current search / filter criteria.</p>`;

  container.querySelectorAll(".session-item").forEach((el) => {
    el.addEventListener("click", async () => {
      state.activeSessionId = el.dataset.sid;
      $("global-session-select").value = state.activeSessionId;
      await syncBurstSelectors();
      renderSessionsList();
      await loadOverview();
    });
  });
}

async function loadOverview() {
  if (!state.activeSessionId) return;
  const ov = await apiJson(`/api/session/${encodeURIComponent(state.activeSessionId)}/overview`);
  state.overview = ov;

  $("insp-title").textContent = ov.title;
  $("insp-desc").textContent = ov.description || ov.source;

  const jumps = $("insp-jump-btns");
  jumps.innerHTML = ov.has_iq
    ? `<button class="btn btn-secondary" data-jump="spectrum" type="button">Spectrum</button>` +
      `<button class="btn btn-secondary" data-jump="waterfall" type="button">Waterfall</button>` +
      `<button class="btn btn-secondary" data-jump="iq" type="button">IQ Explorer</button>` +
      `<button class="btn btn-secondary" data-jump="cellular" type="button">Cellular</button>`
    : "";
  jumps.querySelectorAll("button[data-jump]").forEach((b) => {
    b.addEventListener("click", () => switchTab(b.dataset.jump));
  });

  if (ov.has_walk_telemetry && ov.walk_telemetry) {
    $("insp-iq-section").classList.add("hidden");
    if ($("insp-segments-section")) $("insp-segments-section").classList.add("hidden");
    $("insp-walk-section").classList.remove("hidden");
    const wt = ov.walk_telemetry;
    const rel = wt.reliability || {};

    renderKpis("insp-kpis", [
      { label: "Manifest", value: wt.manifest_status || "unavailable", sub: wt.manifest_file || "none" },
      { label: "Unique BSSIDs", value: String(wt.unique_bssids ?? 0), sub: `Summary: ${wt.summary_file || "computed"}` },
      { label: "MARK Events", value: String(wt.mark_count ?? 0), sub: "Button / scripted marks" },
      { label: "rx_queue_peak", value: `${rel.rx_queue_peak_max ?? 0} / ${rel.queue_cap_bytes ?? 4096} B`, sub: `UART drops: ${rel.uart_dropped_max_cumulative ?? 0}` },
      { label: "Parser Errors", value: String(rel.parser_errors_max ?? 0), sub: `Cleanup: ${rel.radio_cleanup_logged ? "logged" : "n/a"}` },
    ]);

    const mBody = $("table-walk-marks").querySelector("tbody");
    const marks = wt.marks || [];
    mBody.innerHTML = marks.length
      ? marks
          .map(
            (m) =>
              `<tr><td>${m.tick ?? 0}</td><td>${m.elapsed_ms ?? 0}</td><td>${m.segment ?? 0}</td>` +
              `<td>${escHtml(m.source || "walk")}</td><td>${escHtml(m.detail || "")}</td></tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="muted">No MARK events recorded in this bundle.</td></tr>`;

    const cBody = $("table-walk-channels").querySelector("tbody");
    const chs = wt.channels || [];
    cBody.innerHTML = chs.length
      ? chs
          .map(
            (c) =>
              `<tr><td>${c.channel}</td><td>${fmtNum(c.score, 2)}</td><td>${c.unique_aps ?? 0}</td>` +
              `<td>${c.beacons ?? 0}</td><td>${fmtNum(c.rssi_mean, 1)}</td><td>${fmtNum(c.dwell_s, 1)}</td></tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="muted">No per-channel summary table available.</td></tr>`;

    const curve = wt.discovery_curve || [];
    const curveBox = $("walk-curve-box");
    if (curve.length) {
      curveBox.classList.remove("hidden");
      drawWalkDiscoveryCanvas(curve);
    } else {
      curveBox.classList.add("hidden");
    }
  } else {
    $("insp-walk-section").classList.add("hidden");
    $("insp-iq-section").classList.remove("hidden");
    const tm = ov.timing || {};
    const seg = ov.segmented_run || null;
    const kpiItems = [
      { label: "Bursts", value: String(ov.burst_count || 0), sub: tm.has_discontinuities ? "Discontinuous" : "Continuous" },
      { label: "Sample Rate", value: `${fmtNum((ov.sample_rate_hz || 0) / 1e6, 2)} MS/s`, sub: `Center ${fmtNum((ov.center_freq_hz || 0) / 1e6, 2)} MHz` },
      { label: "Capture / Gap", value: `${fmtNum((tm.total_capture_us || 0) / 1000, 2)} / ${fmtNum((tm.total_gap_us || 0) / 1000, 2)} ms`, sub: `eta = ${fmtNum((tm.capture_duty_cycle || 0) * 100, 2)}%` },
      { label: "Source", value: ov.kind, sub: ov.source },
    ];
    if (seg && seg.is_segmented) {
      kpiItems.push(
        {
          label: "Segments",
          value: `${seg.segment_count} (${seg.decode_segments_completed} done)`,
          sub: `decode=${seg.decode_mode || "n/a"} | phase=${seg.phase_mode || "n/a"}`,
        },
        {
          label: "Disk / Runtime",
          value: seg.disk_used_mb !== null && seg.disk_used_mb !== undefined
            ? `${fmtNum(seg.disk_used_mb, 2)} MB` + (seg.disk_budget_mb ? ` / ${fmtNum(seg.disk_budget_mb, 1)} MB` : "")
            : "n/a",
          sub: `Runtime ${fmtDurationS(seg.elapsed_s)}` + (seg.duration_budget_s ? ` / ${fmtDurationS(seg.duration_budget_s)}` : ""),
        },
        {
          label: "Decode Queue",
          value: `depth ${seg.decode_queue_depth}` + (seg.decode_queue_max ? `/${seg.decode_queue_max}` : ""),
          sub: `HWM ${seg.decode_queue_high_water} | bp ${seg.decode_backpressure_waits}w/${seg.decode_backpressure_deferred}d`,
        }
      );
    }
    renderKpis("insp-kpis", kpiItems);

    const segSec = $("insp-segments-section");
    if (segSec) {
      if (seg && seg.is_segmented && Array.isArray(seg.segments) && seg.segments.length) {
        segSec.classList.remove("hidden");
        const sBody = $("table-insp-segments").querySelector("tbody");
        sBody.innerHTML = seg.segments
          .map((item) => {
            const okCls = item.decode_status === "completed" ? "badge-ok" : "badge-warn";
            return (
              `<tr><td>${escHtml(item.segment_id)}</td>` +
              `<td>${item.freq_mhz !== null && item.freq_mhz !== undefined ? fmtNum(item.freq_mhz, 1) : "—"}</td>` +
              `<td>${item.bursts_count ?? 0}</td>` +
              `<td><span class="badge ${okCls}">${escHtml(item.decode_status)}</span></td>` +
              `<td>${item.lte_pci_detected ?? 0}/${item.lte_mib_decoded ?? 0}</td>` +
              `<td>${item.nr_pci_detected ?? 0}/${item.nr_mib_decoded ?? 0}</td>` +
              `<td>${fmtNum((item.bytes_on_disk || 0) / 1024, 1)}</td></tr>`
            );
          })
          .join("");
      } else {
        segSec.classList.add("hidden");
      }
    }
    const bBody = $("table-insp-bursts").querySelector("tbody");
    bBody.innerHTML = (ov.bursts || [])
      .map(
        (b) =>
          `<tr><td>${b.burst_index}</td><td>${b.ts_us}</td><td>${b.capture_us}</td><td>${b.gap_us}</td>` +
          `<td>${b.sample_count}</td><td><span class="badge ${b.crc32_ok ? "badge-ok" : "badge-err"}">${escHtml(b.crc32)}</span></td>` +
          `<td>${b.pll_in_window ? "LOCK" : "UNLOCK"}</td><td>${b.clipped}</td></tr>`
      )
      .join("");
  }
}

function drawWalkDiscoveryCanvas(points) {
  const canvas = $("canvas-walk-discovery");
  const { ctx, w, h } = setupCanvas(canvas, 190);
  const pad = { l: 44, r: 16, t: 14, b: 28 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  ctx.fillStyle = "#070b11";
  ctx.fillRect(0, 0, w, h);

  const maxT = Math.max(1, ...points.map((p) => p.elapsed_ms || 0));
  const maxB = Math.max(1, ...points.map((p) => p.unique_bssids || 0));
  const xMap = (t) => pad.l + (t / maxT) * pw;
  const yMap = (b) => pad.t + ph - (b / maxB) * ph;

  ctx.strokeStyle = "#22c55e";
  ctx.lineWidth = 2;
  ctx.beginPath();
  points.forEach((p, idx) => {
    const x = xMap(p.elapsed_ms || 0);
    const y = yMap(p.unique_bssids || 0);
    if (idx === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();

  ctx.fillStyle = "#8ea3bf";
  ctx.font = "11px ui-monospace, monospace";
  ctx.fillText(`${maxB}`, 8, pad.t + 10);
  ctx.fillText("0", 24, pad.t + ph);
  ctx.fillText("0 s", pad.l, h - 8);
  ctx.fillText(`${(maxT / 1000).toFixed(1)} s`, w - pad.r - 42, h - 8);
}

/* ==================== EVENT WIRING ==================== */

function initEvents() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $("global-session-select").addEventListener("change", async (e) => {
    state.activeSessionId = e.target.value;
    await syncBurstSelectors();
    renderSessionsList();
    await loadActiveTabData();
  });

  $("btn-refresh-all").addEventListener("click", async () => {
    await loadHealthAndSessions(true);
    await loadActiveTabData();
  });

  $("auto-refresh-select").addEventListener("change", (e) => {
    setAutoRefreshInterval(Number(e.target.value));
  });

  $("btn-live-open").addEventListener("click", async (e) => {
    const sid = e.target.dataset.sid;
    if (!sid) return;
    await loadHealthAndSessions(true);
    if (state.sessions.some((s) => s.id === sid)) {
      state.activeSessionId = sid;
      $("global-session-select").value = sid;
      await syncBurstSelectors();
      switchTab("sessions");
    }
  });

  $("btn-spec-update").addEventListener("click", () => loadSpectrum());
  $("btn-wf-update").addEventListener("click", () => loadWaterfall());
  $("wf-cmap").addEventListener("change", () => {
    if (state.waterfall && state.waterfall.iq_available) drawWaterfallCanvas(state.waterfall);
  });
  $("btn-iq-update").addEventListener("click", () => loadIq());
  $("btn-cell-decode").addEventListener("click", () => loadCellular(true));

  $("btn-sky-predict").addEventListener("click", () => loadSky(state.customTleActive));
  $("btn-sky-custom-tle").addEventListener("click", () => loadSky(true));
  $("btn-sky-clear-tle").addEventListener("click", () => {
    $("sky-custom-tle").value = "";
    loadSky(false);
  });
  if ($("btn-sky-attribute")) {
    $("btn-sky-attribute").addEventListener("click", () => runSkySignalAttribution());
  }
  ["attr-freq-mhz", "attr-obs-time"].forEach((id) => {
    const el = $(id);
    if (el) el.addEventListener("input", () => { el.dataset.userEdited = "1"; });
  });

  $("btn-sessions-rescan").addEventListener("click", async () => {
    await loadHealthAndSessions(true);
    await loadOverview();
  });

  let searchDebounce = null;
  $("session-search-input").addEventListener("input", (e) => {
    state.sessionSearchQuery = e.target.value || "";
    if (searchDebounce) clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => {
      fetchFilteredSessions().catch((err) => showStatus(`Search error: ${err.message}`, true));
    }, 180);
  });

  $("session-band-filter").addEventListener("change", (e) => {
    state.sessionBandFilter = e.target.value || "all";
    fetchFilteredSessions().catch((err) => showStatus(`Filter error: ${err.message}`, true));
  });

  $("session-decoded-only").addEventListener("change", (e) => {
    state.sessionDecodedOnly = Boolean(e.target.checked);
    fetchFilteredSessions().catch((err) => showStatus(`Filter error: ${err.message}`, true));
  });

  $("session-filters").querySelectorAll("button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.sessionFilter = btn.dataset.filter;
      $("session-filters").querySelectorAll("button").forEach((b) => b.classList.toggle("active", b === btn));
      fetchFilteredSessions().catch((err) => showStatus(`Filter error: ${err.message}`, true));
    });
  });

  // Interactive spectrum hover readout.
  const specCanvas = $("canvas-spectrum");
  specCanvas.addEventListener("mousemove", (ev) => {
    if (!state.spectrum || !state.spectrum.iq_available || !state.spectrum.psd_db.length) return;
    const rect = specCanvas.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const padL = 58;
    const padR = 20;
    const pw = Math.max(1, rect.width - padL - padR);
    const frac = Math.max(0, Math.min(1, (x - padL) / pw));
    const idx = Math.round(frac * (state.spectrum.psd_db.length - 1));
    drawSpectrumCanvas(state.spectrum, idx);
  });
  specCanvas.addEventListener("mouseleave", () => {
    if (state.spectrum && state.spectrum.iq_available) drawSpectrumCanvas(state.spectrum, null);
  });
}

window.addEventListener("DOMContentLoaded", async () => {
  initEvents();
  try {
    await loadHealthAndSessions(false);
    await loadActiveTabData();
  } catch (err) {
    showStatus(`Failed to initialize observatory: ${err.message}`, true);
  }
});
