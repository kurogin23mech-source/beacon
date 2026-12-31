const { invoke } = window.__TAURI__.core;

let pollTimer = null;
let lastProjectJson = null;
let cloudMode = false;

let cloudWs = null;
let cloudWsReconnectTimer = null;
let cloudWsPingInterval = null;
let cloudWsReconnectAttempts = 0;
const CLOUD_WS_RECONNECT_MAX_MS = 30000;

let _cachedApiUrl = null;
async function getApiUrl() {
  if (_cachedApiUrl) return _cachedApiUrl;
  try {
    _cachedApiUrl = await invoke('cloud_get_api_url');
  } catch (_e) {
    _cachedApiUrl = 'https://beacon-ai.dev';
  }
  return _cachedApiUrl;
}

function apiUrlToWsHost(apiUrl) {
  return apiUrl.replace(/^https?:\/\//, '').replace(/\/$/, '');
}

let state = {
  project: null, expanded: new Set(), lastUpdate: null, connected: false, error: null,
  activeTab: 'dashboard',
  showGraph: false, graphFilterDeps: true,
  retros: [], retroContent: null,
  documents: [], documentContent: null, documentOverlay: null,
  hiddenStatuses: new Set(['cancelled']),
  projectVersion: null,
  hideEntryDone: new Set(),
  collapsedEntries: new Set(),
  sortAsc: true,
  searchQuery: '',
  showReleaseGraph: false,
  expandedDeployId: null,
  releasesSubTab: 'service',
  expandedPushId: null,
  cloudDiag: null,
  cloudProjectId: null,
  projectPath: null,
  sessionNotes: [],
  sessionView: 'notes',
  sessionLogs: [],
  showCancelled: new Set(),
  searchResults: null,
  searchFacets: { type: {}, status: {}, priority: {}, scope: {} },
  searchTotal: 0,
  searchLoading: false,
  searchToken: 0,
  searchTypeFilter: 'all',
  menuOpen: false,
  openEntryId: null,
  documentsScopeFilter: 'all',
  selectedDeployEnv: 'all',
  auth: {},
  projects: [],
  milestoneEntries: {},
  entriesLoading: new Set(),
  targetTab: {},
  decisions: null,
  decisionsLoading: false,
  deliverables: null,
  deliverablesLoading: false,
  projectExtras: { pushes: null, deployments: null, worktree_sessions: null },
};

async function loadProject() {
  try {
    let json;
    if (cloudMode && state.cloudProjectId) {
      json = await invoke('cloud_load_project', { projectId: state.cloudProjectId });
    } else {
      json = await invoke('load_project_json');
    }
    if (!json) return;
    const data = JSON.parse(json);
    const newJson = JSON.stringify(data);
    if (newJson !== lastProjectJson) {
      lastProjectJson = newJson;
      seedMilestoneEntriesCache(data);
      state.project = data;
      state.lastUpdate = new Date();
      state.connected = true;
      state.error = null;
      renderOnDataChange();
    }
  } catch (e) {
    if (!state.error) {
      state.error = String(e);
      state.connected = false;
      stopPolling(); stopWatcher();
      renderProjectSelector();
    }
  }
}

const dataSource = {
  loadDocuments: async () => {
    state.documents = cloudMode
      ? JSON.parse(await invoke('cloud_list_documents'))
      : JSON.parse(await invoke('get_documents', { scope: '' }));
  },
  loadRetros: async () => {
    state.retros = cloudMode
      ? JSON.parse(await invoke('cloud_list_retros'))
      : JSON.parse(await invoke('list_retros'));
  },
  loadRetroContent: async (week) => {
    state.retroContent = cloudMode
      ? JSON.parse(await invoke('cloud_get_retro', { week }))
      : JSON.parse(await invoke('get_retro_content', { week }));
  },
  loadSessionNotes: async () => {
    state.sessionNotes = cloudMode
      ? JSON.parse(await invoke('cloud_list_notes'))
      : [];
  },
  loadSessionLogs: async () => {
    try {
      state.sessionLogs = cloudMode && typeof invoke === 'function'
        ? JSON.parse(await invoke('cloud_list_session_logs', { limit: 5 }))
        : [];
    } catch (_e) {
      state.sessionLogs = [];
    }
  },
  loadDecisions: async () => {
    try {
      if (cloudMode && typeof invoke === 'function') {
        const r = JSON.parse(await invoke('cloud_list_decisions', { limit: 500 }));
        state.decisions = Array.isArray(r) ? r
          : (r && Array.isArray(r.decisions) ? r.decisions : []);
      } else {
        state.decisions = [];
      }
    } catch (_e) {
      state.decisions = [];
    }
  },
  loadDeliverables: async () => {
    try {
      if (cloudMode && typeof invoke === 'function') {
        const r = JSON.parse(await invoke('cloud_list_deliverables'));
        state.deliverables = Array.isArray(r) ? r
          : (r && Array.isArray(r.deliverables) ? r.deliverables : []);
      } else {
        state.deliverables = [];
      }
    } catch (_e) {
      state.deliverables = [];
    }
  },
  loadDocumentContent: async (docId) => {
    if (cloudMode) {
      state.documentContent = JSON.parse(await invoke('cloud_get_document', { docId }));
      return;
    }
    const content = await invoke('get_document_content', { docId });
    let title = docId, scope = 'memo', body = content;
    if (content.startsWith('---')) {
      const parts = content.split('---', 3);
      if (parts.length >= 3) {
        for (const line of parts[1].trim().split('\n')) {
          if (line.startsWith('scope:')) scope = line.split(':', 2)[1].trim();
        }
        body = parts[2].trim();
      }
    }
    const m = body.match(/^# (.+)/m);
    if (m) title = m[1];
    state.documentContent = { doc_id: docId, title, scope, content: body };
  },
  getDocContentById: async (docId) => {
    if (cloudMode) {
      const d = JSON.parse(await invoke('cloud_get_document', { docId }));
      return (d && d.content) || '';
    }
    return await invoke('get_document_content', { docId });
  },
  loadDmApprovalHistory: async (_pid, _limit) => {
    throw new Error('DM approval history is Web-only in this build. Open the Web UI to view the audit trail.');
  },
  loadMyProfile: async () => {
    state.myProfile = null;
  },
  updateMyProfile: async (_displayName) => {
    throw new Error('Profile editing is Web-only in this build. Open the Web UI to set your display name.');
  },
  loadOrgs: async () => {
    state.orgs = [];
  },
  loadOrgOverviews: async () => {
    state.orgOverviews = state.orgOverviews || {};
  },
  loadProjectMembers: async (pid) => JSON.parse(
    await invoke('cloud_list_members', { projectId: pid }),
  ),
  inviteMember: async (pid, email, role) => JSON.parse(
    await invoke('cloud_invite_member', { projectId: pid, args: { email, role } }),
  ),
  changeMemberRole: async (pid, email, role) => JSON.parse(
    await invoke('cloud_change_member_role', { projectId: pid, args: { email, role } }),
  ),
  removeMember: async (pid, email) => JSON.parse(
    await invoke('cloud_remove_member', { projectId: pid, args: { email } }),
  ),
  createInvitation: async (pid, email, role) => JSON.parse(
    await invoke('cloud_create_invitation', { projectId: pid, args: { email, role } }),
  ),
  listInvitations: async (pid) => JSON.parse(
    await invoke('cloud_list_invitations', { projectId: pid }),
  ),
  cancelInvitation: async (pid, invitationId) => JSON.parse(
    await invoke('cloud_cancel_invitation', { projectId: pid, args: { invitationId } }),
  ),
  previewInvitation: async (token) => JSON.parse(
    await invoke('cloud_preview_invitation', { args: { token } }),
  ),
  acceptInvitation: async (token, displayName) => JSON.parse(
    await invoke('cloud_accept_invitation', { args: { token, displayName: displayName || '' } }),
  ),
  setProjectArchived: async (_pid, action) => {
    if (!cloudMode) {
      throw new Error('Local projects cannot be archived from the UI. Move the project folder instead.');
    }
    if (action === 'archive') {
      await invoke('cloud_archive_project');
    } else if (action === 'unarchive') {
      await invoke('cloud_unarchive_project');
    } else {
      throw new Error(`Unknown archive action: ${action}`);
    }
  },
};

async function _cloudApi(path, fallback) {
  try {
    const token = await invoke('cloud_get_auth_token');
    const apiUrl = await getApiUrl();
    const res = await fetch(`${apiUrl}${path}`, {
      headers: token ? { 'Authorization': `Bearer ${token}` } : {},
    });
    if (!res.ok) return fallback;
    return await res.json();
  } catch (_e) {
    return fallback;
  }
}

function seedMilestoneEntriesCache(project) {
  if (!project) return;
  if (Array.isArray(project.milestones)) {
    for (const ms of project.milestones) {
      if (Array.isArray(ms.entries)) {
        state.milestoneEntries[ms.id] = ms.entries;
      }
    }
  }
  for (const k of ['pushes', 'deployments', 'worktree_sessions']) {
    if (Array.isArray(project[k])) {
      state.projectExtras[k] = project[k];
    }
  }
}

function hydrateProjectEntries(project) {
  if (!project || typeof project !== 'object') return project;
  if (Array.isArray(project.milestones)) {
    for (const ms of project.milestones) {
      if (ms.entries === undefined) {
        ms.entries = state.milestoneEntries[ms.id] || [];
      }
    }
  }
  for (const k of ['pushes', 'deployments', 'worktree_sessions']) {
    if (project[k] === undefined && Array.isArray(state.projectExtras[k])) {
      project[k] = state.projectExtras[k];
    }
  }
  return project;
}

async function fetchMilestoneEntries(msId) {
  if (!cloudMode || !state.cloudProjectId) return;
  if (state.entriesLoading.has(msId)) return;
  state.entriesLoading.add(msId);
  try {
    const data = await _cloudApi(
      `/api/projects/${encodeURIComponent(state.cloudProjectId)}/milestones/${encodeURIComponent(msId)}/entries`,
      null,
    );
    const entries = (data && data.entries) || [];
    state.milestoneEntries[msId] = entries;
    if (state.project && Array.isArray(state.project.milestones)) {
      const ms = state.project.milestones.find(m => m.id === msId);
      if (ms) ms.entries = entries;
    }
  } finally {
    state.entriesLoading.delete(msId);
    render();
  }
}

function refreshExpandedMilestoneEntries() {
  if (!cloudMode) return;
  for (const msId of state.expanded) {
    fetchMilestoneEntries(msId);
  }
}

function startPolling() { if (!pollTimer) pollTimer = setInterval(loadProject, 2000); }
function stopPolling() { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } }

async function connectCloudWebSocket(projectId) {
  closeCloudWebSocket();
  if (!projectId) return;

  let token;
  try {
    token = await invoke('cloud_get_auth_token');
  } catch (e) {
    state.connected = false;
    state.error = String(e);
    render();
    return;
  }

  const apiUrl = await getApiUrl();
  const wsHost = apiUrlToWsHost(apiUrl);
  const url = `wss://${wsHost}/ws/projects/${encodeURIComponent(projectId)}?token=${encodeURIComponent(token)}`;
  let ws;
  try {
    ws = new WebSocket(url);
  } catch (e) {
    state.connected = false;
    state.error = `WS construct failed: ${e}`;
    render();
    return;
  }
  cloudWs = ws;

  ws.onopen = () => {
    cloudWsReconnectAttempts = 0;
    state.connected = true;
    state.error = null;
    const dot = document.querySelector('.status-dot');
    if (dot) dot.classList.remove('offline');
    const label = document.querySelector('.connection-label');
    if (label) label.textContent = 'live';
    if (cloudWsPingInterval) clearInterval(cloudWsPingInterval);
    cloudWsPingInterval = setInterval(() => {
      if (cloudWs && cloudWs.readyState === WebSocket.OPEN) cloudWs.send('ping');
    }, 30000);
  };

  ws.onmessage = (event) => {
    let msg;
    try { msg = JSON.parse(event.data); } catch (_) { return; }
    if (msg.type === 'document_change') {
      if (typeof applyDocumentChange === 'function') applyDocumentChange(msg.data);
      return;
    }
    if (msg.type === 'ws_ready' || msg.type === 'project_changed') {
      state.connected = true;
      state.error = null;
      loadProject();
      return;
    }
  };

  ws.onerror = () => {
    state.connected = false;
    if (state.project) render();
  };

  ws.onclose = async (ev) => {
    if (cloudWsPingInterval) { clearInterval(cloudWsPingInterval); cloudWsPingInterval = null; }
    cloudWs = null;
    state.connected = false;

    if (ev && ev.code === 4401) {
      state.error = 'Not signed in. Run `beacon auth login` to enable live updates.';
      if (state.project) render();
      return;
    }
    if (ev && ev.code === 4404) {
      state.error = 'This project does not exist or has been deleted.';
      if (state.project) render();
      return;
    }
    if (ev && ev.code === 4403) {
      if (ev.reason === 'forbidden') {
        state.error = 'You do not have access to this project. Ask the owner to invite you.';
        if (state.project) render();
        return;
      }
      try {
        await invoke('cloud_refresh_auth_token');
        cloudWsReconnectAttempts = 0;
        connectCloudWebSocket(projectId);
        return;
      } catch (e) {
        state.error = 'Session expired. Run `beacon auth login` to sign in again.';
        if (state.project) render();
        return;
      }
    }

    if (!cloudMode || state.cloudProjectId !== projectId) return;
    cloudWsReconnectAttempts += 1;
    const delay = Math.min(1000 * (2 ** (cloudWsReconnectAttempts - 1)), CLOUD_WS_RECONNECT_MAX_MS);
    if (state.project) render();
    cloudWsReconnectTimer = setTimeout(() => {
      cloudWsReconnectTimer = null;
      if (cloudMode && state.cloudProjectId === projectId) {
        connectCloudWebSocket(projectId);
      }
    }, delay);
  };
}

function closeCloudWebSocket() {
  if (cloudWsReconnectTimer) { clearTimeout(cloudWsReconnectTimer); cloudWsReconnectTimer = null; }
  if (cloudWsPingInterval) { clearInterval(cloudWsPingInterval); cloudWsPingInterval = null; }
  if (cloudWs) {
    cloudWs.onclose = null;
    cloudWs.onerror = null;
    try { cloudWs.close(); } catch (_) {}
    cloudWs = null;
  }
  cloudWsReconnectAttempts = 0;
}

let unlistenWatcher = null;
async function startWatcher() {
  if (unlistenWatcher) return;
  if (window.__TAURI__?.event) {
    unlistenWatcher = await window.__TAURI__.event.listen('beacon-changed', () => loadProject());
  }
}
function stopWatcher() { if (unlistenWatcher) { unlistenWatcher(); unlistenWatcher = null; } }

let unlistenProjectSwitch = null;
async function startProjectSwitchListener() {
  if (unlistenProjectSwitch) return;
  if (window.__TAURI__?.event) {
    unlistenProjectSwitch = await window.__TAURI__.event.listen('project-changed', async () => {
      stopWatcher();
      closeCloudWebSocket();
      state.project = null;
      state.expanded.clear();
      lastProjectJson = '';
      state.cloudProjectId = null;
      cloudMode = false;
      state.connected = false;
      state.error = null;
      render();
      await loadProject();
      await startWatcher();
    });
  }
}

async function doSelectCloudProject(projectId) {
  closeCloudWebSocket();
  cloudMode = true;
  state.cloudProjectId = projectId;
  state.error = null; state.project = null; state.expanded.clear();
  state.documents = []; state.documentContent = null;
  state.retros = []; state.retroContent = null;
  state.activeTab = 'dashboard'; lastProjectJson = null;
  state.projectPath = 'cloud:' + projectId;
  state.searchQuery = '';
  state.searchResults = null;
  state.searchFacets = { type: {}, status: {}, priority: {}, scope: {} };
  state.searchTotal = 0;
  state.searchLoading = false;
  state.searchTypeFilter = 'all';
  const _searchInput = document.getElementById('search-input');
  if (_searchInput) _searchInput.value = '';
  try {
    await loadProject();
    if (state.project) {
      for (const ms of state.project.milestones || []) {
        if (ms.status === 'in_progress') state.expanded.add(ms.id);
      }
      render();
    }
    connectCloudWebSocket(projectId);
  } catch (e) { state.error = String(e); renderProjectSelector(); }
}

async function doSelectProject(path) {
  try {
    cloudMode = false;
    state.cloudProjectId = null;
    closeCloudWebSocket();
    stopPolling(); stopWatcher();
    await invoke('set_project_dir', { dir: path });
    state.error = null; state.project = null; state.expanded.clear();
    state.documents = []; state.documentContent = null;
    state.retros = []; state.retroContent = null;
    state.activeTab = 'dashboard'; lastProjectJson = null;
    state.projectPath = path;
    state.searchQuery = '';
    state.searchResults = null;
    state.searchFacets = { type: {}, status: {}, priority: {}, scope: {} };
    state.searchTotal = 0;
    state.searchLoading = false;
    state.searchTypeFilter = 'all';
    const _searchInput = document.getElementById('search-input');
    if (_searchInput) _searchInput.value = '';
    await loadProject();
    if (state.project) {
      for (const ms of state.project.milestones || []) {
        if (ms.status === 'in_progress') state.expanded.add(ms.id);
      }
      render(); startWatcher();
    }
  } catch (e) { state.error = String(e); renderProjectSelector(); }
}

async function renderProjectSelector() {
  const app = document.getElementById('app');
  let localProjects = [], cloudProjects = [], authenticated = false;
  try { localProjects = await invoke('list_projects'); } catch (e) {}
  try { authenticated = await invoke('is_authenticated'); } catch (e) {}
  if (authenticated) {
    try {
      cloudProjects = JSON.parse(await invoke('cloud_list_projects'));
    } catch (e) { state.cloudError = String(e); }
  }
  const localOnly = localProjects.filter(p => p.mode === 'local');

  app.innerHTML = `
    <div class="open-prompt fade-in">
      <h1 style="font-family:var(--font-mono);font-size:2rem;font-weight:700;">Beacon</h1>
      <p style="font-size:0.8rem;color:var(--text-dim);font-style:italic;">Where humans and AI are bound together.</p>
      ${state.error ? `<p style="font-size:0.75rem;color:var(--cancelled);">${esc(state.error)}</p>` : ''}
      <div style="width:100%;max-width:480px;margin-top:24px;">
        ${localOnly.length > 0 ? `<div class="summary-label">Local Projects</div>
          ${localOnly.map(p => `<div class="project-item" data-action="select-project" data-path="${esc(p.path)}"><div class="project-item-name">${esc(p.name)}</div><div class="project-item-id">${esc(p.path)}</div></div>`).join('')}` : ''}
        ${cloudProjects.length > 0 ? `<div class="summary-label" style="margin-top:16px;">Cloud Projects</div>
          ${cloudProjects.filter(p => !p.archived).map(p => `<div class="project-item" data-action="select-cloud-project" data-project-id="${esc(p.project_id)}"><div class="project-item-name">${esc(p.name)} <span style="font-size:0.65rem;color:var(--info)">cloud</span></div><div class="project-item-id">${esc(p.project_id)}</div></div>`).join('')}` : ''}
        ${!authenticated && localOnly.length === 0 ? `<p style="color:var(--text-dim);font-size:0.8rem;margin-top:12px;">Run <code style="color:var(--accent)">beacon auth login</code> to access cloud projects,<br>or <code style="color:var(--accent)">beacon init</code> to create a local project.</p>` : ''}
        ${state.cloudError ? `<p style="color:var(--warning);font-size:0.75rem;margin-top:12px;">Cloud error: ${esc(state.cloudError)}<br><span style="color:var(--text-dim);">Run <code style="color:var(--accent)">beacon auth login</code> to refresh.</span></p>` : ''}
        ${state.cloudDiag ? `<pre style="color:var(--text-dim);font-size:0.65rem;margin-top:8px;white-space:pre-wrap;border:1px solid var(--border);padding:8px;border-radius:3px;">${esc(state.cloudDiag)}</pre>` : ''}
        <button data-action="cloud-diagnose" style="margin-top:12px;font-size:0.7rem;padding:3px 10px;background:transparent;border:1px solid var(--border);border-radius:3px;color:var(--text-dim);cursor:pointer;font-family:inherit;">Diagnose cloud</button>
      </div>
    </div>`;
  bindEvents();
}

const PLATFORM = {
  headerTag: 'beacon desktop',
  getConnectionTitle: () => cloudMode ? 'live = cloud API watcher' : 'live = local file watcher',
  versionBadgeHTML: () => {
    state.projectVersion = computeProjectVersion(state.project);
    return renderVersionBadge();
  },
  getFooterLeftHTML: () => `<div>${cloudMode ? 'cloud' : 'local'}</div>`,
  getArchiveButtonHTML: (p) => cloudMode
    ? `<button class="sort-toggle" data-action="archive-cloud-project" style="font-size:0.65rem;color:var(--text-dim);">Archive</button>`
    : '',
  footerStaggerClass: 'stagger-3',
  accountMenuItemsHTML: () => `
    <button class="account-menu-item" data-action="goto-admin">Admin</button>
    <button class="account-menu-item danger" data-action="logout">Sign out</button>
  `,
};

function render() {
  const app = document.getElementById('app');
  if (!state.project) return;
  renderShell(app);
}

async function renderMenu() {
  const currentPath = state.projectPath || '';
  const root = document.getElementById('menu-root');
  if (!root) return;

  const renderLocalSection = (localProjects) => {
    const localOnly = (localProjects || []).filter(p => p.mode === 'local');
    if (localOnly.length === 0) return '';
    return `<div class="menu-section">
      <div class="menu-section-title">Local Projects</div>
      ${localOnly.map(p => `<button class="menu-item ${p.path === currentPath ? 'current' : ''}" data-action="menu-select-project" data-path="${esc(p.path)}">${esc(p.name)}<div class="menu-item-sub">${esc(p.path)}</div></button>`).join('')}
    </div>`;
  };

  const renderCloudSection = (cloudProjects) => {
    const list = (cloudProjects || []).filter(p => !p.archived);
    if (list.length === 0) return '';
    return `<div class="menu-section">
      <div class="menu-section-title">Cloud Projects</div>
      ${list.map(p => `<button class="menu-item ${('cloud:' + p.project_id) === currentPath ? 'current' : ''}" data-action="menu-select-cloud-project" data-project-id="${esc(p.project_id)}">${esc(p.name)}<div class="menu-item-sub">${esc(p.project_id)}</div></button>`).join('')}
    </div>`;
  };

  root.innerHTML = `
    <div class="menu-overlay" data-action="close-menu"></div>
    <div class="menu-panel">
      <div class="menu-header"><span class="menu-title">Menu</span><button class="menu-close" data-action="close-menu">×</button></div>
      <div id="menu-projects-body">
        <div class="menu-section"><div class="menu-user" style="color:var(--text-dim);">Loading…</div></div>
      </div>
    </div>`;
  root.querySelectorAll('[data-action]').forEach(el => el.addEventListener('click', handleAction));

  const refillBody = (localProjects, cloudProjects) => {
    const body = document.getElementById('menu-projects-body');
    if (!body) return;
    const localHtml = renderLocalSection(localProjects);
    const cloudHtml = renderCloudSection(cloudProjects);
    body.innerHTML = (localHtml + cloudHtml) ||
      '<div class="menu-section"><div class="menu-user" style="color:var(--text-dim);">No projects.</div></div>';
    body.querySelectorAll('[data-action]').forEach(el => el.addEventListener('click', handleAction));
  };

  const localP = invoke('list_projects').catch(() => []);
  const cloudP = (async () => {
    try {
      const auth = await invoke('is_authenticated');
      if (!auth) return [];
      return JSON.parse(await invoke('cloud_list_projects'));
    } catch (_e) { return []; }
  })();
  Promise.all([localP, cloudP]).then(([localProjects, cloudProjects]) => {
    refillBody(localProjects, cloudProjects);
  });
}

function closeMenu() { document.getElementById('menu-root').innerHTML = ''; }

function bindEvents() {
  document.querySelectorAll('[data-action]').forEach(el => {
    el.addEventListener('click', handleAction);
  });
}

async function handleAction(e) {
  const el = e.currentTarget;
  const action = el.dataset.action;
  if (action === 'toggle-entry' && e.target.closest('.entry-children')) return;
  e.stopPropagation();

  const TAURI_PLATFORM_INTERCEPTS = new Set(['goto-admin', 'logout']);
  if (!TAURI_PLATFORM_INTERCEPTS.has(action)) {
    if (handleCommonAction(action, el)) return;
  }

  switch (action) {
    case 'goto-admin': {
      try { if (typeof closeAccountMenu === 'function') closeAccountMenu(); } catch (_) {}
      const apiUrl = await getApiUrl();
      const url = `${apiUrl}/admin`;
      try {
        if (window.__TAURI__?.shell?.open) {
          await window.__TAURI__.shell.open(url);
        } else {
          await navigator.clipboard.writeText(url);
          alert(`Admin URL copied to clipboard:\n${url}`);
        }
      } catch (err) {
        alert(`Failed to open Admin URL (${url}): ${err}`);
      }
      break;
    }
    case 'logout': {
      try { if (typeof closeAccountMenu === 'function') closeAccountMenu(); } catch (_) {}
      try {
        await invoke('cloud_logout');
      } catch (err) {
        alert(`Sign out failed: ${err}`);
        break;
      }
      closeCloudWebSocket();
      stopPolling();
      stopWatcher();
      cloudMode = false;
      state.cloudProjectId = null;
      state.project = null;
      state.expanded.clear();
      lastProjectJson = null;
      state.projectPath = null;
      state.error = null;
      renderProjectSelector();
      break;
    }

    case 'select-project': await doSelectProject(el.dataset.path); break;
    case 'select-cloud-project': await doSelectCloudProject(el.dataset.projectId); break;
    case 'menu-select-project': closeMenu(); await doSelectProject(el.dataset.path); break;
    case 'menu-select-cloud-project': closeMenu(); await doSelectCloudProject(el.dataset.projectId); break;

    case 'copy-doc-link': {
      const apiUrl = await getApiUrl();
      const url = `${apiUrl}/?project=${state.cloudProjectId}#doc/${el.dataset.docId}`;
      await navigator.clipboard.writeText(url);
      el.textContent = 'Copied!';
      setTimeout(() => { el.textContent = 'Copy web link'; }, 1500);
      break;
    }
    case 'open-menu': await renderMenu(); break;
    case 'cloud-diagnose': {
      state.cloudDiag = 'Running...';
      renderProjectSelector();
      state.cloudDiag = await invoke('cloud_diagnose').catch(e => String(e));
      renderProjectSelector();
      break;
    }
    case 'export-json': await exportProject(); break;
    case 'archive-cloud-project': await archiveCloudProject(); break;
  }
}

async function archiveCloudProject() {
  if (!state.cloudProjectId) return;
  if (!confirm('Archive this project? It will be hidden from the project list.')) return;
  try {
    await invoke('cloud_archive_project');
    closeMenu();
    state.cloudProjectId = null; state.project = null;
    renderProjectSelector();
  } catch (e) { alert('Failed to archive: ' + e); }
}

async function exportProject() {
  try {
    let project, documents = [], retros = [];
    if (cloudMode && state.cloudProjectId) {
      project = JSON.parse(await invoke('cloud_load_project', { projectId: state.cloudProjectId }));
      try { documents = JSON.parse(await invoke('cloud_list_documents')); } catch (e) {}
      try { retros = JSON.parse(await invoke('cloud_list_retros')); } catch (e) {}
    } else {
      project = JSON.parse(await invoke('load_project_json'));
      try { documents = JSON.parse(await invoke('get_documents', { scope: '' })); } catch (e) {}
      try { retros = JSON.parse(await invoke('list_retros')); } catch (e) {}
    }
    const blob = new Blob([JSON.stringify({ ...project, documents, retros }, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url;
    a.download = `${state.cloudProjectId || 'project'}.json`;
    document.body.appendChild(a); a.click();
    document.body.removeChild(a); URL.revokeObjectURL(url);
  } catch (e) { alert('Export failed: ' + e); }
}

function _tryReconnect() {
  if (!state.project) return;
  if (cloudMode) {
    if (cloudWs && cloudWs.readyState === WebSocket.OPEN) return;
    connectCloudWebSocket(state.cloudProjectId);
  } else {
    startWatcher();
    loadProject();
  }
}

if (window.__TAURI__?.event) {
  window.__TAURI__.event.listen('tauri://focus', _tryReconnect);
}
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') _tryReconnect();
});

async function init() {
  startProjectSwitchListener();
  try {
    await loadProject();
    if (state.project) {
      for (const ms of state.project.milestones || []) {
        if (ms.status === 'in_progress') state.expanded.add(ms.id);
      }
      render(); startWatcher(); return;
    }
  } catch (e) {}
  renderProjectSelector();
}

if (window.__TAURI__) init();
else document.addEventListener('DOMContentLoaded', () => { if (window.__TAURI__) init(); });
