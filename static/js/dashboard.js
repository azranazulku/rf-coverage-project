/* Desktop dashboard: map, statistics, playback and model comparison. */
'use strict';

const map = L.map('map', { zoomControl: true }).setView([39.925, 32.837], 16);
RF.tileLayer().addTo(map);

const state = {
  sessions: [],
  sessionId: null,        // null = all sessions
  activeSessionId: null,  // session currently being recorded
  data: [],
  viewMode: 'points',
  showRoute: false,
  playback: false,
  playTimer: null,
  fitPending: true,
};
let markers = [];
let heatLayer = null;
let routeLine = null;

const $ = id => document.getElementById(id);
const slider = $('playback-slider');

const refMarker = L.marker([39.925, 32.837], {
  draggable: true, title: 'Reference point (signal source)', icon: RF.refIcon(),
}).addTo(map);
refMarker.on('dragend', () => {
  const p = refMarker.getLatLng();
  $('ref-lat').value = p.lat.toFixed(6);
  $('ref-lon').value = p.lng.toFixed(6);
  $('save-ref-btn').classList.toggle('hidden', state.sessionId === null);
});

function setReference(lat, lon) {
  if (lat == null || lon == null) return;
  refMarker.setLatLng([lat, lon]);
  $('ref-lat').value = Number(lat).toFixed(6);
  $('ref-lon').value = Number(lon).toFixed(6);
}

function sessionQuery() {
  return state.sessionId === null ? 'all' : String(state.sessionId);
}

// --- sessions -----------------------------------------------------------------

async function loadSessions(selectDefault) {
  const [sessions, status] = await Promise.all([RF.getJson('/api/sessions'), RF.getJson('/api/status')]);
  state.sessions = sessions;
  state.activeSessionId = status.active_session ? status.active_session.id : null;

  const select = $('session-select');
  const previous = select.value;
  select.innerHTML = '';
  for (const s of sessions) {
    const opt = document.createElement('option');
    opt.value = String(s.id);
    const live = s.id === state.activeSessionId ? ' ● recording' : '';
    opt.textContent = `#${s.id} ${s.name} (${s.point_count} pts)${live}`;
    select.appendChild(opt);
  }
  const all = document.createElement('option');
  all.value = 'all';
  all.textContent = 'All measurements';
  select.appendChild(all);

  if (selectDefault) {
    const pick = state.activeSessionId ?? (sessions[0] ? sessions[0].id : null);
    select.value = pick === null ? 'all' : String(pick);
  } else {
    select.value = previous || 'all';
  }
  applySessionSelection();
}

function applySessionSelection() {
  const value = $('session-select').value;
  state.sessionId = value === 'all' || value === '' ? null : Number(value);
  const session = state.sessions.find(s => s.id === state.sessionId);
  const info = $('session-info');
  if (session) {
    const end = session.ended_at ? RF.formatTime(session.ended_at) : 'now';
    info.textContent = `${session.started_at.slice(0, 10)}, ${RF.formatTime(session.started_at)} – ${end}`;
    if (session.ref_lat != null) setReference(session.ref_lat, session.ref_lon);
  } else {
    info.textContent = 'Every session together.';
  }
  $('save-ref-btn').classList.add('hidden');
  $('export-csv').href = `/api/export?format=csv&session=${sessionQuery()}`;
  $('export-geojson').href = `/api/export?format=geojson&session=${sessionQuery()}`;
}

$('session-select').addEventListener('change', () => {
  applySessionSelection();
  state.fitPending = true;
  state.playback = false;
  stopPlay();
  $('compare-result').classList.add('hidden');
  refresh();
});

// --- map ----------------------------------------------------------------------

function visiblePoints() {
  if (!state.playback) return state.data;
  return state.data.slice(0, Number(slider.value) + 1);
}

function clearLayers() {
  markers.forEach(m => map.removeLayer(m));
  markers = [];
  if (heatLayer) { map.removeLayer(heatLayer); heatLayer = null; }
  if (routeLine) { map.removeLayer(routeLine); routeLine = null; }
}

function renderMap() {
  clearLayers();
  const data = visiblePoints().filter(p => p.latitude != null && p.longitude != null);

  if (state.viewMode === 'heat') {
    const heat = data.filter(p => p.signal_dbm != null)
      .map(p => [p.latitude, p.longitude, Math.max(0, Math.min(1, (p.signal_dbm + 100) / 70))]);
    heatLayer = L.heatLayer(heat, { radius: 22, blur: 18, maxZoom: 18 }).addTo(map);
  } else {
    for (const p of data) {
      const marker = L.circleMarker([p.latitude, p.longitude], {
        radius: 6, fillColor: RF.signalColor(p.signal_dbm), color: '#0f1115', weight: 1, fillOpacity: 0.9,
      }).addTo(map);
      marker.bindPopup(
        `<div class="popup-row"><b>Signal:</b> ${p.signal_dbm ?? '—'} dBm</div>` +
        `<div class="popup-row"><b>Network:</b> ${RF.escapeHtml(p.ssid ?? '—')} ${RF.band(p.freq_mhz)}</div>` +
        `<div class="popup-row"><b>Lat / lon:</b> ${p.latitude.toFixed(6)}, ${p.longitude.toFixed(6)}</div>` +
        `<div class="popup-row"><b>GPS:</b> ${p.satellites ?? '—'} sats, HDOP ${p.hdop ?? '—'}</div>` +
        `<div class="popup-row"><b>Time:</b> ${RF.formatTime(p.timestamp)}</div>`
      );
      markers.push(marker);
    }
  }
  if (state.showRoute && data.length > 1) {
    routeLine = L.polyline(data.map(p => [p.latitude, p.longitude]), {
      color: '#4f8cff', weight: 2, opacity: 0.6, dashArray: '4 4',
    }).addTo(map);
  }
  $('point-count').textContent = data.length;
  if (state.fitPending && data.length > 0) {
    map.fitBounds(data.map(p => [p.latitude, p.longitude]), { padding: [40, 40], maxZoom: 18 });
    state.fitPending = false;
  }
}

// --- data refresh ---------------------------------------------------------------

async function fetchMeasurements() {
  const data = await RF.getJson(`/api/measurements?session=${sessionQuery()}`);
  const lastId = rows => (rows.length ? rows[rows.length - 1].id : null);
  const unchanged = data.length === state.data.length && lastId(data) === lastId(state.data);
  state.data = data;
  if (unchanged && !state.fitPending && markers.length + (heatLayer ? 1 : 0) > 0) return; // keeps popups open
  slider.max = Math.max(0, state.data.length - 1);
  if (!state.playback) slider.value = slider.max;
  renderMap();
}

async function fetchStatus() {
  const s = await RF.getJson('/api/status');
  const dot = $('live-dot');
  dot.className = 'dot ' + (s.active_session ? 'rec' : (s.collector_online ? 'live' : 'stale'));
  const latest = s.latest;
  $('signal-value').textContent = latest && latest.signal_dbm != null ? `${latest.signal_dbm} dBm` : '—';
  $('last-update').textContent = latest ? RF.formatTime(latest.timestamp) : '—';
  const nowActive = s.active_session ? s.active_session.id : null;
  if (nowActive !== state.activeSessionId) await loadSessions(false);
}

async function fetchStats() {
  const s = await RF.getJson(`/api/stats?session=${sessionQuery()}`);
  const fmt = (v, unit) => (v != null ? `${v}${unit}` : '—');
  $('stat-min').textContent = fmt(s.min_dbm, ' dBm');
  $('stat-max').textContent = fmt(s.max_dbm, ' dBm');
  $('stat-avg').textContent = fmt(s.avg_dbm, ' dBm');
  $('stat-std').textContent = s.stdev_dbm != null ? `±${s.stdev_dbm} dB` : '—';
  const weak = $('stat-weak');
  weak.textContent = s.signal_count ? s.weak_point_count : '—';
  weak.className = 'value ' + (s.weak_point_count > 0 ? 'bad' : '');
  $('stat-area').textContent = s.coverage_area_km2 ?? '—';
}

async function refresh() {
  try {
    await Promise.all([fetchMeasurements(), fetchStatus(), fetchStats()]);
  } catch (e) {
    console.error('refresh failed', e);
  }
}

// --- controls ---------------------------------------------------------------------

document.querySelectorAll('.toggle-btn[data-mode]').forEach(btn => {
  btn.addEventListener('click', () => {
    const mode = btn.dataset.mode;
    if (mode === 'route') {
      state.showRoute = !state.showRoute;
      btn.classList.toggle('active', state.showRoute);
    } else {
      state.viewMode = mode;
      document.querySelectorAll('.toggle-btn[data-mode="points"], .toggle-btn[data-mode="heat"]')
        .forEach(b => b.classList.toggle('active', b.dataset.mode === mode));
    }
    renderMap();
  });
});

function updatePlaybackLabel() {
  const label = $('playback-time');
  if (!state.playback || state.data.length === 0) { label.textContent = 'showing all points'; return; }
  const idx = Number(slider.value);
  const p = state.data[idx];
  label.textContent = p ? `${idx + 1} / ${state.data.length} — ${RF.formatTime(p.timestamp)}` : '';
}

function stopPlay() {
  if (state.playTimer) { clearInterval(state.playTimer); state.playTimer = null; }
  $('play-btn').textContent = '▶ Play';
}

slider.addEventListener('input', () => {
  state.playback = Number(slider.value) < state.data.length - 1;
  updatePlaybackLabel();
  renderMap();
});

$('reset-playback-btn').addEventListener('click', () => {
  state.playback = false;
  slider.value = slider.max;
  stopPlay();
  updatePlaybackLabel();
  renderMap();
});

$('play-btn').addEventListener('click', () => {
  if (state.playTimer) { stopPlay(); return; }
  state.playback = true;
  if (Number(slider.value) >= state.data.length - 1) slider.value = 0;
  $('play-btn').textContent = '⏸ Pause';
  state.playTimer = setInterval(() => {
    const idx = Number(slider.value);
    if (idx >= state.data.length - 1) { stopPlay(); return; }
    slider.value = idx + 1;
    updatePlaybackLabel();
    renderMap();
  }, 180);
});

$('panel-toggle').addEventListener('click', () => $('side-panel').classList.toggle('open'));

// --- comparison ---------------------------------------------------------------------

// Fixed colour per model (dark-theme categorical slots, validated order); Okumura-Hata is the grey reference.
const MODEL_COLORS = {
  random_forest: '#338ced',
  linear_regression: '#e76624',
  knn: '#00a888',
  gradient_boosting: '#d28e05',
  log_distance: '#e24d8b',
  okumura_hata: '#8b909c',
};
const MODEL_ORDER = ['random_forest', 'linear_regression', 'knn', 'gradient_boosting', 'log_distance', 'okumura_hata'];
const BASELINES = ['log_distance', 'okumura_hata'];
let lastParams = null;

const signed = v => `${v > 0 ? '+' : ''}${v}%`;

function renderRmseTable(data) {
  const rnd = data.evaluation.random, spa = data.evaluation.spatial;
  const names = MODEL_ORDER.filter(n => n in rnd.model_rmse)
    .sort((a, b) => rnd.model_rmse[a] - rnd.model_rmse[b]);
  const cell = (ev, n) => {
    const best = n === ev.best_model;
    return `<td class="${best ? 'best' : ''}">${ev.model_rmse[n].toFixed(2)}${best ? ' ★' : ''}</td>`;
  };
  $('rmse-table').innerHTML =
    '<tr><th>Model</th><th>Random CV</th><th>Spatial CV</th></tr>' +
    names.map(n => `<tr class="${BASELINES.includes(n) ? 'baseline' : ''}">
        <td><span class="swatch-line" style="background:${MODEL_COLORS[n]};"></span>${RF.modelLabel(n)}</td>
        ${cell(rnd, n)}${cell(spa, n)}</tr>`).join('');
}

function setSigned(id, random, spatial) {
  const el = $(id);
  el.textContent = `${signed(random)} / ${signed(spatial)}`;
  el.title = 'random CV / spatial CV';
  el.style.color = random >= 0 && spatial >= 0 ? '#33c17a' : (random < 0 && spatial < 0 ? '#e5484d' : '#e6b800');
}

function drawCompareChart(result) {
  const w = 270, h = 150, pad = 26;
  const pts = result.points, curve = result.okumura_curve;
  const maxDist = Math.max(...pts.map(p => p.distance_m), ...curve.map(p => p.distance_m), 1);
  const values = pts.flatMap(p => [p.actual, p.ml_prediction])
    .concat(curve.flatMap(p => [p.okumura_prediction, p.log_distance_prediction]));
  const minS = Math.min(...values), maxS = Math.max(...values);
  const x = d => pad + (d / maxDist) * (w - 2 * pad);
  const y = s => h - pad - ((s - minS) / (maxS - minS || 1)) * (h - 2 * pad);
  const line = key => curve.map((p, i) => `${i ? 'L' : 'M'} ${x(p.distance_m).toFixed(1)} ${y(p[key]).toFixed(1)}`).join(' ');
  const best = result.best_model;
  const actual = pts.map(p => `<circle cx="${x(p.distance_m).toFixed(1)}" cy="${y(p.actual).toFixed(1)}" r="2.4" fill="#e6e8eb"><title>${p.distance_m} m: measured ${p.actual} dBm</title></circle>`).join('');
  const ml = pts.map(p => `<circle cx="${x(p.distance_m).toFixed(1)}" cy="${y(p.ml_prediction).toFixed(1)}" r="2" fill="${MODEL_COLORS[best]}" fill-opacity="0.85"><title>${p.distance_m} m: ${RF.modelLabel(best)} ${p.ml_prediction} dBm</title></circle>`).join('');
  $('compare-chart').innerHTML = `
    <svg width="${w}" height="${h}" style="display:block;margin:0 auto;">
      <text x="${pad}" y="12" fill="#8b909c" font-size="9">${maxS.toFixed(0)} dBm</text>
      <text x="${pad}" y="${h - 4}" fill="#8b909c" font-size="9">${minS.toFixed(0)} dBm</text>
      <text x="${w - pad}" y="${h - 4}" fill="#8b909c" font-size="9" text-anchor="end">${maxDist.toFixed(0)} m</text>
      <path d="${line('okumura_prediction')}" fill="none" stroke="${MODEL_COLORS.okumura_hata}" stroke-width="2" stroke-dasharray="4 3"/>
      <path d="${line('log_distance_prediction')}" fill="none" stroke="${MODEL_COLORS.log_distance}" stroke-width="2"/>
      ${ml}${actual}
    </svg>
    <div style="display:flex;gap:10px;flex-wrap:wrap;justify-content:center;font-size:10px;color:var(--muted);margin-top:4px;">
      <span>● measured</span>
      <span><span class="swatch-line" style="background:${MODEL_COLORS[best]};height:6px;width:6px;border-radius:50%;"></span>${RF.modelLabel(best)}</span>
      <span><span class="swatch-line" style="background:${MODEL_COLORS.log_distance};"></span>fitted log-distance</span>
      <span><span class="swatch-line" style="background:${MODEL_COLORS.okumura_hata};"></span>Okumura-Hata</span>
    </div>`;
}

function drawLearningCurve(c) {
  const w = 270, h = 190, padL = 30, padR = 10, padT = 24, padB = 26;
  const names = MODEL_ORDER.filter(n => n in c.rmse);
  const all = names.flatMap(n => c.rmse[n]).concat([c.okumura_rmse]);
  const lo = Math.floor(Math.min(...all)), hi = Math.ceil(Math.max(...all));
  const step = (w - padL - padR) / Math.max(1, c.sizes.length - 1);
  const x = i => padL + i * step;
  const y = v => padT + (hi - v) / (hi - lo || 1) * (h - padT - padB);
  const grid = [lo, (lo + hi) / 2, hi].map(v => `<line x1="${padL}" x2="${w - padR}" y1="${y(v)}" y2="${y(v)}" stroke="#262b36"/>
      <text x="${padL - 4}" y="${y(v) + 3}" fill="#8b909c" font-size="9" text-anchor="end">${v.toFixed(0)}</text>`).join('');
  const ticks = c.sizes.map((s, i) => `<text x="${x(i)}" y="${h - 12}" fill="#8b909c" font-size="9" text-anchor="middle">${s}</text>`).join('');
  const lines = names.map(n => {
    const v = c.rmse[n];
    const d = v.map((val, i) => `${i ? 'L' : 'M'} ${x(i).toFixed(1)} ${y(val).toFixed(1)}`).join(' ');
    const dots = v.map((val, i) => `<circle cx="${x(i).toFixed(1)}" cy="${y(val).toFixed(1)}" r="4" fill="${MODEL_COLORS[n]}" stroke="#161a22" stroke-width="2"><title>${RF.modelLabel(n)}: ${val} dB with ${c.sizes[i]} training points</title></circle>`).join('');
    return `<path d="${d}" fill="none" stroke="${MODEL_COLORS[n]}" stroke-width="2"/>${dots}`;
  }).join('');
  const ok = `<line x1="${padL}" x2="${w - padR}" y1="${y(c.okumura_rmse)}" y2="${y(c.okumura_rmse)}" stroke="${MODEL_COLORS.okumura_hata}" stroke-width="2" stroke-dasharray="4 3"><title>Okumura-Hata: ${c.okumura_rmse} dB (needs no training data)</title></line>`;
  $('curve-chart').innerHTML = `
    <div style="font-size:11px;font-weight:600;margin-bottom:4px;">Test error vs. number of training points</div>
    <svg width="${w}" height="${h}" style="display:block;margin:0 auto;">
      ${grid}${ticks}
      <text x="${(padL + w - padR) / 2}" y="${h - 1}" fill="#8b909c" font-size="9" text-anchor="middle">training points</text>
      <text x="2" y="10" fill="#8b909c" font-size="9">RMSE (dB)</text>
      ${ok}${lines}
    </svg>
    <div style="display:flex;gap:4px 10px;flex-wrap:wrap;justify-content:center;font-size:10px;color:var(--muted);margin-top:4px;">
      ${names.concat(['okumura_hata']).map(n => `<span><span class="swatch-line" style="background:${MODEL_COLORS[n]};"></span>${RF.modelLabel(n)}</span>`).join('')}
    </div>
    <div class="hint">Spatial CV, ${c.folds} held-out areas, ${c.repeats} random subsets per size. Where a line flattens, more points stop helping.</div>`;
}

$('compare-btn').addEventListener('click', async () => {
  const err = $('compare-error');
  err.classList.add('hidden');
  $('compare-result').classList.add('hidden');
  $('curve-chart').innerHTML = '';
  $('curve-error').classList.add('hidden');
  const params = new URLSearchParams({ session: sessionQuery() });
  for (const [key, id] of [['lat', 'ref-lat'], ['lon', 'ref-lon'], ['freq', 'ref-freq'], ['tx', 'ref-tx']]) {
    const v = $(id).value.trim();
    if (v !== '') params.set(key, v);
  }
  const btn = $('compare-btn'), wait = $('compare-wait');
  btn.disabled = true;
  btn.textContent = 'Computing…';
  wait.classList.remove('hidden');
  try {
    const data = await RF.getJson(`/api/compare?${params}`);
    lastParams = params;
    const rnd = data.evaluation.random, spa = data.evaluation.spatial;
    renderRmseTable(data);
    setSigned('imp-ok', rnd.improvement_vs_okumura_pct, spa.improvement_vs_okumura_pct);
    setSigned('imp-ld', rnd.improvement_vs_log_distance_pct, spa.improvement_vs_log_distance_pct);
    $('bias-ok').textContent = `${data.okumura_bias_db > 0 ? '+' : ''}${data.okumura_bias_db} dB`;
    const fit = data.log_distance_fit;
    $('ld-n').textContent = `${fit.path_loss_exponent} (${fit.signal_at_1m_dbm} dBm @1 m)`;
    if (!$('ref-freq').value) $('ref-freq').placeholder = `auto (${data.reference.frequency_mhz})`;
    drawCompareChart(data);
    $('compare-result').classList.remove('hidden');
  } catch (e) {
    err.textContent = e.message || 'Comparison failed.';
    err.classList.remove('hidden');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Compare';
    wait.classList.add('hidden');
  }
});

$('curve-btn').addEventListener('click', async () => {
  if (!lastParams) return;
  const btn = $('curve-btn'), wait = $('curve-wait'), err = $('curve-error');
  btn.disabled = true;
  wait.classList.remove('hidden');
  err.classList.add('hidden');
  try {
    drawLearningCurve(await RF.getJson(`/api/learning-curve?${lastParams}`));
  } catch (e) {
    err.textContent = e.message || 'Learning curve failed.';
    err.classList.remove('hidden');
  } finally {
    btn.disabled = false;
    wait.classList.add('hidden');
  }
});

$('save-ref-btn').addEventListener('click', async () => {
  if (state.sessionId === null) return;
  const p = refMarker.getLatLng();
  try {
    await RF.control('POST', `/api/sessions/${state.sessionId}/reference`, { lat: p.lat, lon: p.lng });
    $('save-ref-btn').classList.add('hidden');
    await loadSessions(false);
  } catch (e) {
    if (e.message !== 'Cancelled') alert(e.message);
  }
});

// --- start ------------------------------------------------------------------------

setReference(39.925, 32.837);
loadSessions(true).then(refresh);
setInterval(refresh, 3000);
