const NAV_ITEMS = [
   { href: '/dashboard', label: 'Dashboard', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></svg>' },
   { href: '/display', label: 'Display', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>' },
   { href: '/connections', label: 'Connections', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>' },
   { href: '/diagnostics', label: 'Diagnostics', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="16" y2="17"/></svg>' },
];

function normalizePath(path) {
  if (path === '/' || path.endsWith('/index.html')) return '/dashboard';
  if (path === '/log-page') return '/diagnostics';
  return path.replace(/\.html$/, '');
}

function renderSidebar() {
  const current = normalizePath(location.pathname);
  const html = [
    '<div class="brand">',
    '  <div class="brand-icon">',
    '    <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">',
    '      <path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z"/>',
    '    </svg>',
    '  </div>',
    '  <span>Flight Tracker</span>',
    '</div>',
    '<nav class="nav-list" aria-label="Primary">',
    NAV_ITEMS.map(item => {
      const isActive = item.href === current;
      return '<a ' + (isActive ? 'aria-current="page" ' : '') + 'class="nav-item' + (isActive ? ' active' : '') + '" href="' + item.href + '">' + item.icon + item.label + '</a>';
    }).join(''),
    '</nav>',
    '<div class="sidebar-footer">',
    '  <div class="conn-pill" id="connPill">',
    '    <span class="dot"></span>',
    '    <span id="connText">Connecting...</span>',
    '  </div>',
    '</div>'
  ].join('\n');

  const container = document.getElementById('sidebar-container');
  if (container) container.innerHTML = html;
}

renderSidebar();

function setConn(cls, label){
  document.getElementById('connPill').className = 'conn-pill ' + cls;
  document.getElementById('connText').textContent = label;
}

const PAUSE_WHY = {
  image: 'Showing test image — live flight updates are paused.',
  color: 'Showing solid color — live flight updates are paused.',
  blank: 'Screen blanked from Diagnostics — live flight updates are paused.',
  manual: 'Live flight updates are paused.'
};

function trackerStatus(t, s){
  if (!t) return ['st-off', 'Offline', 'Cannot reach the tracker.'];
  const tracking = !!t.trackingActive;
  const paused = t.paused;
  let state, label, detail;
  if (t.standalone) {
    [state, label, detail] = ['', 'Standalone', 'Run flight-tracker.py to start tracking.'];
  } else if (!t.configured) {
    [state, label, detail] = ['', 'Setup required', 'Configure the feeder and matrix.'];
  } else if (!tracking) {
    [state, label, detail] = ['', 'Stopped', 'Start tracking to monitor nearby flights.'];
  } else if (paused) {
    [state, label, detail] = ['st-blank', 'Paused', PAUSE_WHY[t.reason] || PAUSE_WHY.manual];
  } else if (t.feederError) {
    [state, label, detail] = ['st-blank', 'Feeder offline', t.feederError + ' Retrying automatically.'];
  } else if (!s) {
    [state, label, detail] = ['st-off', 'Matrix offline', 'Trying to reconnect to the matrix.'];
  } else if (!s.on) {
    [state, label, detail] = ['', 'Display off', 'Check the display schedule or power.'];
  } else if (s.mode !== 'flight' || !t.preview) {
    [state, label, detail] = ['st-blank', 'Standby', 'Waiting for the next flight.'];
  } else {
    [state, label, detail] = ['st-live', 'Live', 'Showing the latest frame sent by the Pi.'];
  }
  return [state, label, detail];
}

async function readStatus(){
  const get = path => fetch(path).then(r => r.ok ? r.json() : null).catch(() => null);
  const t = await get('/tracker');
  const board = t?.configured && t.trackingActive ? await get('/status') : null;
  const [state, label] = trackerStatus(t, board);
  setConn(state, label);
  return {tracker:t, board};
}
