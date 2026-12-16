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

function renderRmseBars(modelRmse, best) {
  const max = Math.max(...Object.values(modelRmse));
  $('rmse-bars').innerHTML = Object.entries(modelRmse)
    .sort((a, b) => a[1] - b[1])
    .map(([name, rmse]) => {
      const pct = Math.max(4, (rmse / max) * 100);
      const isBest = name === best;
      const color = name === 'okumura_hata' ? '#8b909c' : (isBest ? '#33c17a' : '#4f8cff');
      return `<div style="margin:4px 0;">
          <div style="display:flex;justify-content:space-between;font-size:10.5px;color:var(--muted);">
            <span>${RF.modelLabel(name)}${isBest ? ' ★' : ''}</span><span>${rmse.toFixed(2)} dB</span>
          </div>
          <div style="background:var(--panel-2);border-radius:4px;height:6px;overflow:hidden;">
            <div style="width:${pct}%;height:100%;background:${color};"></div>
          </div></div>`;
    }).join('');
}

function drawCompareChart(result) {
  const w = 270, h = 150, pad = 26;
  const pts = result.points, curve = result.okumura_curve;
  const maxDist = Math.max(...pts.map(p => p.distance_m), ...curve.map(p => p.distance_m), 1);
  const values = pts.flatMap(p => [p.actual, p.ml_prediction]).concat(curve.map(p => p.okumura_prediction));
  const minS = Math.min(...values), maxS = Math.max(...values);
  const x = d => pad + (d / maxDist) * (w - 2 * pad);
  const y = s => h - pad - ((s - minS) / (maxS - minS || 1)) * (h - 2 * pad);
  const path = curve.map((p, i) => `${i ? 'L' : 'M'} ${x(p.distance_m).toFixed(1)} ${y(p.okumura_prediction).toFixed(1)}`).join(' ');
  const actual = pts.map(p => `<circle cx="${x(p.distance_m).toFixed(1)}" cy="${y(p.actual).toFixed(1)}" r="2.4" fill="#e6e8eb"/>`).join('');
  const ml = pts.map(p => `<circle cx="${x(p.distance_m).toFixed(1)}" cy="${y(p.ml_prediction).toFixed(1)}" r="2" fill="#4f8cff" fill-opacity="0.85"/>`).join('');
  $('compare-chart').innerHTML = `
    <svg width="${w}" height="${h}" style="display:block;margin:0 auto;">
      <text x="${pad}" y="12" fill="#8b909c" font-size="9">${maxS.toFixed(0)} dBm</text>
      <text x="${pad}" y="${h - 4}" fill="#8b909c" font-size="9">${minS.toFixed(0)} dBm</text>
      <text x="${w - pad}" y="${h - 4}" fill="#8b909c" font-size="9" text-anchor="end">${maxDist.toFixed(0)} m</text>
      <path d="${path}" fill="none" stroke="#e6b800" stroke-width="1.6" stroke-dasharray="3 3"/>
      ${ml}${actual}
    </svg>
    <div style="display:flex;gap:10px;justify-content:center;font-size:10px;color:var(--muted);margin-top:4px;">
      <span>● measured</span><span style="color:#4f8cff;">● ${RF.modelLabel(result.best_model)}</span>
      <span style="color:#e6b800;">- - Okumura-Hata</span>
    </div>`;
}

$('compare-btn').addEventListener('click', async () => {
  const err = $('compare-error');
  err.classList.add('hidden');
  $('compare-result').classList.add('hidden');
  const params = new URLSearchParams({ session: sessionQuery() });
  for (const [key, id] of [['lat', 'ref-lat'], ['lon', 'ref-lon'], ['freq', 'ref-freq'], ['tx', 'ref-tx']]) {
    const v = $(id).value.trim();
    if (v !== '') params.set(key, v);
  }
  try {
    const data = await RF.getJson(`/api/compare?${params}`);
    $('rmse-ml-label').textContent = `${RF.modelLabel(data.best_model)} RMSE (best)`;
    $('rmse-ml').textContent = `${data.ml_rmse_db} dB`;
    $('rmse-ok').textContent = `${data.okumura_rmse_db} dB`;
    $('bias-ok').textContent = `${data.okumura_bias_db > 0 ? '+' : ''}${data.okumura_bias_db} dB`;
    const imp = $('improvement');
    imp.textContent = `${data.improvement_pct >= 0 ? '+' : ''}${data.improvement_pct}%`;
    imp.style.color = data.improvement_pct >= 0 ? '#33c17a' : '#e5484d';
    if (!$('ref-freq').value) $('ref-freq').placeholder = `auto (${data.reference.frequency_mhz})`;
    renderRmseBars(data.model_rmse, data.best_model);
    drawCompareChart(data);
    $('compare-result').classList.remove('hidden');
  } catch (e) {
    err.textContent = e.message || 'Comparison failed.';
    err.classList.remove('hidden');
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
