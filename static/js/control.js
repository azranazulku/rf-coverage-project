/* Phone control page: start/stop recording and watch GPS + Wi-Fi live. */
'use strict';

const $ = id => document.getElementById(id);
const miniMap = L.map('mini-map', { zoomControl: false, attributionControl: true })
  .setView([39.925, 32.837], 16);
RF.tileLayer().addTo(miniMap);

let track = null;
let refMarker = null;
let hereMarker = null;
let activeSession = null;
let lastPointCount = -1;
let busy = false;

function showError(message) {
  const el = $('action-error');
  el.textContent = message || '';
  el.classList.toggle('hidden', !message);
}

function setText(id, text) { $(id).textContent = text; }

function renderCollector(s) {
  const c = s.collector;
  const dot = $('collector-dot');
  if (!c) {
    dot.className = 'dot stale';
    setText('collector-text', 'collector not running');
  } else if (!s.collector_online) {
    dot.className = 'dot stale';
    setText('collector-text', `collector offline (${Math.round(s.collector_age_s)} s)`);
  } else {
    dot.className = 'dot live';
    setText('collector-text', c.mode === 'mock' ? 'online · mock data' : 'online');
  }

  const wifi = c && c.wifi;
  const sig = $('sig-value');
  if (wifi && wifi.signal_dbm != null) {
    sig.textContent = `${wifi.signal_dbm} dBm`;
    sig.style.color = RF.signalColor(wifi.signal_dbm);
    setText('sig-ssid', wifi.ssid || '—');
    setText('sig-freq', wifi.freq_mhz ? `${RF.band(wifi.freq_mhz)} · ${wifi.freq_mhz} MHz` : '—');
  } else {
    sig.textContent = c ? 'no Wi-Fi' : '—';
    sig.style.color = '#8b909c';
    setText('sig-ssid', '—');
    setText('sig-freq', '—');
  }

  const gps = c && c.gps;
  const warn = $('gps-warning');
  warn.classList.add('hidden');
  if (!c) {
    ['gps-fix', 'gps-sats', 'gps-hdop', 'gps-snr'].forEach(id => setText(id, '—'));
    return;
  }
  if (!c.gps_connected) {
    setText('gps-fix', 'GPS not connected');
    warn.textContent = 'No data from the GPS. Check the Arduino USB cable (expected on /dev/ttyUSB0).';
    warn.classList.remove('hidden');
  } else {
    const fix = $('gps-fix');
    fix.textContent = gps.fix ? 'Yes' : 'No fix yet';
    fix.style.color = gps.fix ? '#33c17a' : '#e6b800';
    if (!gps.fix && gps.in_view > 0) {
      warn.textContent = `Satellites are visible (${gps.in_view}) but there is no fix. Wait in open sky. ` +
        'If it never fixes and SNR stays low (< 30), you may be near a GPS jammer.';
      warn.classList.remove('hidden');
    } else if (!gps.fix) {
      warn.textContent = 'Searching for satellites. A cold start can take a few minutes outdoors.';
      warn.classList.remove('hidden');
    }
  }
  setText('gps-sats', gps ? `${gps.satellites ?? 0} / ${gps.in_view ?? 0}` : '—');
  setText('gps-hdop', gps && gps.hdop != null ? gps.hdop : '—');
  setText('gps-snr', gps && gps.max_snr != null ? `${gps.max_snr} dB-Hz` : '—');

  if (gps && gps.fix) {
    if (!hereMarker) {
      hereMarker = L.circleMarker([gps.lat, gps.lon], {
        radius: 7, color: '#fff', weight: 2, fillColor: '#4f8cff', fillOpacity: 1,
      }).addTo(miniMap);
      miniMap.setView([gps.lat, gps.lon], 17);
    } else {
      hereMarker.setLatLng([gps.lat, gps.lon]);
      if (activeSession) miniMap.panTo([gps.lat, gps.lon], { animate: true });
    }
  }
}

function renderSession(s) {
  activeSession = s.active_session;
  const recording = Boolean(activeSession);
  $('rec-dot').className = recording ? 'dot rec' : 'dot';
  setText('rec-title', recording ? `Recording: ${activeSession.name}` : 'Not recording');
  $('start-form').classList.toggle('hidden', recording);
  $('stop-form').classList.toggle('hidden', !recording);
  $('rec-meta').classList.toggle('hidden', !recording);
  if (recording) {
    setText('rec-points', activeSession.point_count);
    const started = new Date(activeSession.started_at).getTime();
    setText('rec-duration', RF.formatDuration((Date.now() - started) / 1000));
  }
  if (!s.control_configured) {
    showError('Control PIN is not set on the device. Run deploy/install.sh on the Raspberry Pi.');
  }
}

async function renderTrack() {
  if (!activeSession) {
    if (track) { miniMap.removeLayer(track); track = null; }
    lastPointCount = -1;
    return;
  }
  if (activeSession.ref_lat != null) {
    const ll = [activeSession.ref_lat, activeSession.ref_lon];
    if (!refMarker) refMarker = L.marker(ll, { icon: RF.refIcon(), title: 'Reference point' }).addTo(miniMap);
    else refMarker.setLatLng(ll);
  }
  if (activeSession.point_count === lastPointCount) return;
  lastPointCount = activeSession.point_count;
  const rows = await RF.getJson(`/api/measurements?session=${activeSession.id}`);
  if (track) miniMap.removeLayer(track);
  track = L.layerGroup(rows.filter(r => r.latitude != null).map(r => L.circleMarker([r.latitude, r.longitude], {
    radius: 4, weight: 0, fillOpacity: 0.9, fillColor: RF.signalColor(r.signal_dbm),
  }))).addTo(miniMap);
}

async function poll() {
  try {
    const s = await RF.getJson('/api/status');
    renderCollector(s);
    renderSession(s);
    await renderTrack();
  } catch (e) {
    $('collector-dot').className = 'dot stale';
    setText('collector-text', 'device unreachable');
  }
}

async function act(fn) {
  if (busy) return;
  busy = true;
  showError('');
  document.querySelectorAll('button').forEach(b => { b.disabled = true; });
  try {
    await fn();
    await poll();
  } catch (e) {
    if (e.message !== 'Cancelled') showError(e.message);
  } finally {
    busy = false;
    document.querySelectorAll('button').forEach(b => { b.disabled = false; });
  }
}

$('start-btn').addEventListener('click', () => act(async () => {
  const result = await RF.control('POST', '/api/sessions/start', {
    name: $('session-name').value.trim(),
    reference_here: $('ref-here').checked,
  });
  $('session-name').value = '';
  if (result.warning) setTimeout(() => showError(result.warning), 0);
}));

$('stop-btn').addEventListener('click', () => act(async () => {
  if (!confirm('Stop recording this session?')) throw new Error('Cancelled');
  await RF.control('POST', '/api/sessions/stop');
}));

$('ref-now-btn').addEventListener('click', () => act(async () => {
  if (!activeSession) return;
  await RF.control('POST', `/api/sessions/${activeSession.id}/reference`, { here: true });
}));

$('forget-pin').addEventListener('click', () => {
  RF.setPin('');
  showError('');
  alert('PIN forgotten. It will be asked again on the next action.');
});

poll();
setInterval(poll, 2000);
