const NAV_ITEMS = [
   { href: '/dashboard', label: 'Dashboard', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></svg>' },
   { href: '/display', label: 'Display', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>' },
   { href: '/connections', label: 'Connections', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>' },
   { href: '/diagnostics', label: 'Diagnostics', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="16" y2="17"/></svg>' },
];

function normalizePath(path) {
  if (path === '/' || path.endsWith('/index.html')) return '/';
  return path;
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
      const isActive = item.href === current || (item.href === '/' && current === '/');
      return '<a class="nav-item' + (isActive ? ' active' : '') + '" href="' + item.href + '">' + item.icon + item.label + '</a>';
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
