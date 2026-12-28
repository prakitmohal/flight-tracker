const NAV_ITEMS = [
   { href: '/dashboard', label: 'Dashboard', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></svg>' },
   { href: '/display', label: 'Display', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/></svg>' },
   { href: '/advanced', label: 'Advanced', icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>' },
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
