/* Helpers shared by the dashboard and the phone control page. */
'use strict';

const RF = (() => {
  const PIN_KEY = 'rf-control-pin';

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
  }

  function signalColor(dbm) {
    if (dbm === null || dbm === undefined) return '#8b909c';
    if (dbm >= -60) return '#33c17a';
    if (dbm >= -75) return '#e6b800';
    return '#e5484d';
  }

  function formatTime(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '—';
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }

  function formatDuration(seconds) {
    if (seconds == null || seconds < 0) return '—';
    const s = Math.floor(seconds % 60), m = Math.floor(seconds / 60) % 60, h = Math.floor(seconds / 3600);
    const pad = n => String(n).padStart(2, '0');
    return `${h}:${pad(m)}:${pad(s)}`;
  }

  function band(freq) {
    if (!freq) return '';
    if (freq < 3000) return '2.4 GHz';
    if (freq < 5900) return '5 GHz';
    return '6 GHz';
  }

  function modelLabel(name) {
    return {
      random_forest: 'Random Forest',
      linear_regression: 'Linear Regression',
      knn: 'k-NN',
      gradient_boosting: 'Gradient Boosting',
      log_distance: 'Log-distance (fitted)',
      okumura_hata: 'Okumura-Hata',
      cost231_hata: 'COST-231 Hata',
      fspl: 'Free-space (FSPL)',
    }[name] || name;
  }

  async function getJson(url) {
    const res = await fetch(url, { cache: 'no-store' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(new Error(data.error || res.statusText), { status: res.status });
    return data;
  }

  function getPin() {
    try { return localStorage.getItem(PIN_KEY) || ''; } catch (e) { return ''; }
  }

  function setPin(pin) {
    try {
      if (pin) localStorage.setItem(PIN_KEY, pin); else localStorage.removeItem(PIN_KEY);
    } catch (e) { /* storage unavailable: PIN is asked again next time */ }
  }

  /* State-changing request. Asks for the control PIN when needed. */
  async function control(method, url, body) {
    for (let attempt = 0; attempt < 2; attempt++) {
      let pin = getPin();
      if (!pin) {
        pin = await askPin();
        if (!pin) throw new Error('Cancelled');
      }
      const res = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json', 'X-Control-Token': pin },
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) { setPin(''); continue; }
      if (!res.ok) throw Object.assign(new Error(data.error || res.statusText), { status: res.status });
      setPin(pin);
      return data;
    }
    throw new Error('Wrong control PIN.');
  }

  function askPin() {
    return new Promise(resolve => {
      const wrap = document.createElement('div');
      wrap.className = 'modal-backdrop';
      wrap.innerHTML = `
        <form class="modal" autocomplete="off">
          <h2>Control PIN</h2>
          <div class="hint" style="margin-bottom:10px;">Shown by <code>deploy/install.sh</code>,
            stored in the device's <code>.env</code> file as RF_CONTROL_TOKEN.</div>
          <input class="input" type="password" inputmode="text" autocapitalize="off" required>
          <div class="btn-row" style="margin-top:12px;">
            <button type="button" class="ghost-btn" data-cancel>Cancel</button>
            <button type="submit" class="primary-btn" style="flex:1;">OK</button>
          </div>
        </form>`;
      document.body.appendChild(wrap);
      const input = wrap.querySelector('input');
      input.focus();
      const done = value => { wrap.remove(); resolve(value); };
      wrap.querySelector('[data-cancel]').addEventListener('click', () => done(''));
      wrap.querySelector('form').addEventListener('submit', e => {
        e.preventDefault();
        done(input.value.trim());
      });
    });
  }

  function tileLayer() {
    return L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors', maxZoom: 19,
    });
  }

  function refIcon() {
    return L.divIcon({
      className: '',
      html: '<div style="width:14px;height:14px;border-radius:50%;background:#a855f7;border:2px solid #0f1115;box-shadow:0 0 0 3px rgba(168,85,247,0.25);"></div>',
      iconSize: [14, 14], iconAnchor: [7, 7],
    });
  }

  return {
    escapeHtml, signalColor, formatTime, formatDuration, band, modelLabel,
    getJson, control, getPin, setPin, tileLayer, refIcon,
  };
})();
