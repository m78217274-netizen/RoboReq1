// Shorthand helper to select a single DOM element
const $ = s => document.querySelector(s);

// Storage keys for JWT session, preferences, and optional custom API URL override
const STORAGE_KEYS = {
  token: 'roboreq_token_v2',
  user: 'roboreq_user_v2',
  apiUrl: 'roboreq_api_url_v2',
  currency: 'roboreq_currency_v2'
};

// Safe storage wrapper that falls back cleanly in restricted browser contexts
const safeStorage = {
  get(key) {
    try {
      return localStorage.getItem(key) || sessionStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set(key, val, persistent = true) {
    try {
      if (persistent) {
        localStorage.setItem(key, val);
        sessionStorage.removeItem(key);
      } else {
        sessionStorage.setItem(key, val);
        localStorage.removeItem(key);
      }
    } catch { /* ignore in restricted contexts */ }
  },
  remove(key) {
    try {
      localStorage.removeItem(key);
      sessionStorage.removeItem(key);
    } catch { /* ignore */ }
  }
};

// Centralized API base URL resolution (runtime-config -> user override -> local dev default)
function getApiBaseUrl() {
  const custom = safeStorage.get(STORAGE_KEYS.apiUrl);
  if (custom) return custom.replace(/\/+$/, '');
  const runtimeUrl = (window.ROBOREQ_CONFIG && window.ROBOREQ_CONFIG.API_BASE_URL) || '';
  if (runtimeUrl) return runtimeUrl.replace(/\/+$/, '');
  if (location.protocol === 'http:' || location.protocol === 'https:') {
    if (['5000', '8080'].includes(location.port)) {
      return `${location.origin}/api`;
    }
  }
  return 'http://127.0.0.1:5000/api';
}

// Live application state hydrated from Flask + MySQL API
const state = {
  projects: [],
  requirements: [],
  teams: [],
  suppliers: [],
  quotations: [],
  requisitions: [],
  consolidations: [],
  activity: [],
  dashboard: null,
  agentStatus: null,
  organization: null,
  settings: {
    workspaceName: 'RoboReq Workspace',
    currency: safeStorage.get(STORAGE_KEYS.currency) || 'PKR — Pakistani Rupee'
  }
};

let currentUser = null;
let currentPage = 'overview';
let activeFormType = '';
let editingProjectId = null;
let isLoading = false;
let chatHistory = [
  {
    role: 'agent',
    trace: [
      { step: 'ADK READY', detail: 'Connected to RoboReq 5-Agent Procurement Pipeline (Flask + MySQL + Google ADK)' }
    ],
    html: 'Hello! I am the <strong>RoboReq Procurement Agent</strong>. I coordinate 5 specialized agents: <em>Requirement Analysis</em>, <em>Pakistani Supplier Research</em>, <em>Product Comparison</em>, <em>Team Consolidation</em>, and <em>Requisition PDF/Excel Generation</em>. Choose a quick command or ask me anything.',
    actions: []
  }
];

function formatPkr(num) {
  const curr = state.settings.currency.includes('USD') ? 'USD' : 'PKR';
  return `${curr} ${Math.round(Number(num) || 0).toLocaleString('en-US')}`;
}

function escapeHtml(str) {
  return String(str || '').replace(/[&<>"']/g, m => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[m]));
}

function formatSimpleMarkdown(text) {
  return escapeHtml(text)
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\n/g, '<br>');
}

const names = {
  overview: 'Overview',
  projects: 'Projects',
  requirements: 'Requirements',
  teams: 'Teams',
  suppliers: 'Suppliers',
  quotations: 'Quotations',
  requisitions: 'Requisitions',
  'ai-workspace': 'AI Agent',
  activity: 'Activity Log',
  settings: 'Settings'
};

const badge = s => {
  const str = String(s || '');
  const cls = /pending|unverified|warning|clarif/i.test(str)
    ? 'pending'
    : /review|planning|progress|draft|similar/i.test(str)
      ? 'review'
      : '';
  return `<span class="status ${cls}">${escapeHtml(str)}</span>`;
};

function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => t.classList.remove('show'), 2800);
}

// Centralized authenticated API helper
async function apiRequest(path, options = {}) {
  const token = safeStorage.get(STORAGE_KEYS.token);
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData)) {
    headers['Content-Type'] = headers['Content-Type'] || 'application/json';
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  let res;
  try {
    res = await fetch(`${getApiBaseUrl()}${path}`, { ...options, headers });
  } catch (err) {
    throw new Error(`Cannot reach RoboReq API (${getApiBaseUrl()}). Ensure the Flask server is running.`);
  }

  if (res.status === 401 && !path.startsWith('/login') && !path.startsWith('/register')) {
    signOut(false);
    toast('Session expired. Please sign in again.');
    throw new Error('Authentication expired');
  }

  const contentType = res.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await res.json() : null;

  if (!res.ok) {
    throw new Error((data && data.error) || `Request failed (HTTP ${res.status})`);
  }
  return data;
}

async function downloadAuthenticatedFile(path, fallbackFilename) {
  const token = safeStorage.get(STORAGE_KEYS.token);
  const res = await fetch(`${getApiBaseUrl()}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {}
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || `Download failed (HTTP ${res.status})`);
  }
  const blob = await res.blob();
  const disp = res.headers.get('content-disposition') || '';
  const match = disp.match(/filename="?([^"]+)"?/i);
  const filename = match ? match[1] : fallbackFilename;

  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  toast(`Downloaded ${filename}`);
}

// Refresh all workspace datasets from Flask + MySQL
async function refreshWorkspaceData() {
  if (!currentUser) return;
  isLoading = true;
  try {
    const [dash, proj, reqs, teams, sups, quos, reqns, cons, act, agStatus] = await Promise.all([
      apiRequest('/dashboard'),
      apiRequest('/projects'),
      apiRequest('/requirements'),
      apiRequest('/teams'),
      apiRequest('/suppliers'),
      apiRequest('/quotations'),
      apiRequest('/requisitions'),
      apiRequest('/consolidations'),
      apiRequest('/activity'),
      apiRequest('/agents/status')
    ]);
    state.dashboard = dash;
    state.projects = proj.projects || [];
    state.requirements = reqs.requirements || [];
    state.teams = teams.teams || [];
    state.suppliers = sups.suppliers || [];
    state.quotations = quos.quotations || [];
    state.requisitions = reqns.requisitions || [];
    state.consolidations = cons.consolidations || [];
    state.activity = act.activity || [];
    state.agentStatus = agStatus;
  } finally {
    isLoading = false;
  }
}

/* ---------- Authentication Flow ---------- */
function showAuthError(el, msg, isOk = false) {
  el.textContent = msg;
  el.classList.toggle('ok', isOk);
  el.hidden = !msg;
}

async function enterWorkspace(user) {
  currentUser = user;
  state.settings.workspaceName = user.organization_name || state.settings.workspaceName;
  $('#userInitial').textContent = (user.full_name || user.name || 'U').trim().charAt(0).toUpperCase();
  $('#userName').textContent = user.full_name || user.name;
  $('#userRole').textContent = user.display_role || user.role;
  $('#workspaceNameLabel').textContent = state.settings.workspaceName;
  $('#authScreen').hidden = true;
  $('#appShell').hidden = false;

  try {
    await refreshWorkspaceData();
  } catch (err) {
    toast(err.message);
  }
  render(currentPage);
}

function signOut(showToast = true) {
  safeStorage.remove(STORAGE_KEYS.token);
  safeStorage.remove(STORAGE_KEYS.user);
  currentUser = null;
  $('#appShell').hidden = true;
  $('#authScreen').hidden = false;
  $('#sidebar').classList.remove('open');
  $('#sidebarBackdrop').classList.remove('show');
  if (showToast) toast('Signed out of RoboReq.');
}

document.querySelectorAll('[data-auth-tab]').forEach(btn => {
  btn.addEventListener('click', () => {
    const tab = btn.dataset.authTab;
    document.querySelectorAll('[data-auth-tab]').forEach(b => b.classList.toggle('active', b === btn));
    $('#loginForm').hidden = tab !== 'login';
    $('#signupForm').hidden = tab !== 'signup';
    $('#forgotPanel').hidden = true;
    showAuthError($('#loginError'), '');
    showAuthError($('#signupError'), '');
  });
});

document.querySelectorAll('[data-toggle-pw]').forEach(btn => {
  btn.addEventListener('click', () => {
    const input = document.getElementById(btn.dataset.togglePw);
    const isPw = input.type === 'password';
    input.type = isPw ? 'text' : 'password';
    btn.textContent = isPw ? 'Hide' : 'Show';
  });
});

$('#forgotPwBtn').addEventListener('click', () => {
  $('#loginForm').hidden = true;
  $('#signupForm').hidden = true;
  $('#forgotPanel').hidden = false;
  showAuthError($('#resetMsg'), '');
});

$('#backToLoginBtn').addEventListener('click', () => {
  $('#forgotPanel').hidden = true;
  $('#loginForm').hidden = false;
});

$('#confirmResetBtn').addEventListener('click', async () => {
  const email = $('#resetEmail').value.trim().toLowerCase();
  const new_password = $('#resetNewPw').value;
  if (!email || new_password.length < 6) {
    return showAuthError($('#resetMsg'), 'Enter registered email and a password of at least 6 characters.');
  }
  try {
    const res = await apiRequest('/auth/reset-password', {
      method: 'POST',
      body: JSON.stringify({ email, new_password })
    });
    showAuthError($('#resetMsg'), res.message || 'Password updated. You can sign in now.', true);
  } catch (err) {
    showAuthError($('#resetMsg'), err.message);
  }
});

async function performLogin(email, password, remember = true) {
  const res = await apiRequest('/login', {
    method: 'POST',
    body: JSON.stringify({ email, password })
  });
  safeStorage.set(STORAGE_KEYS.token, res.token, remember);
  safeStorage.set(STORAGE_KEYS.user, JSON.stringify(res.user), remember);
  await enterWorkspace(res.user);
  toast(`Welcome back, ${res.user.full_name}!`);
}

$('#loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  showAuthError($('#loginError'), '');
  const submitBtn = e.target.querySelector('button[type="submit"]');
  submitBtn.disabled = true;
  try {
    await performLogin(
      $('#loginEmail').value.trim().toLowerCase(),
      $('#loginPassword').value,
      $('#rememberMe').checked
    );
  } catch (err) {
    showAuthError($('#loginError'), err.message);
  } finally {
    submitBtn.disabled = false;
  }
});

$('#signupForm').addEventListener('submit', async e => {
  e.preventDefault();
  showAuthError($('#signupError'), '');
  const submitBtn = e.target.querySelector('button[type="submit"]');
  submitBtn.disabled = true;
  try {
    const res = await apiRequest('/register', {
      method: 'POST',
      body: JSON.stringify({
        name: $('#signupName').value.trim(),
        email: $('#signupEmail').value.trim().toLowerCase(),
        role: $('#signupRole').value,
        org: $('#signupOrg').value.trim() || 'RoboReq Workspace',
        password: $('#signupPassword').value
      })
    });
    safeStorage.set(STORAGE_KEYS.token, res.token, true);
    safeStorage.set(STORAGE_KEYS.user, JSON.stringify(res.user), true);
    await enterWorkspace(res.user);
    toast(`Account created for ${res.user.full_name}!`);
  } catch (err) {
    showAuthError($('#signupError'), err.message);
  } finally {
    submitBtn.disabled = false;
  }
});

document.querySelectorAll('[data-demo]').forEach(btn => {
  btn.addEventListener('click', async () => {
    showAuthError($('#loginError'), '');
    const email = btn.dataset.demo === 'admin' ? 'admin@roboreq.pk' : 'lead@roboreq.pk';
    btn.disabled = true;
    try {
      await performLogin(email, 'password123', true);
    } catch (err) {
      showAuthError($('#loginError'), err.message);
    } finally {
      btn.disabled = false;
    }
  });
});

$('#logoutBtn').addEventListener('click', async () => {
  try {
    await apiRequest('/logout', { method: 'POST' });
  } catch { /* stateless logout */ }
  signOut();
});

/* ---------- Workspace Views ---------- */
function getTableConfig(k) {
  if (k === 'projects') {
    return {
      headers: ['ID', 'PROJECT', 'TYPE', 'STATUS', 'TARGET DATE', 'ACTIONS'],
      rows: state.projects.map(p => ({
        cells: [
          `<strong>${escapeHtml(p.code)}</strong>`,
          `<strong>${escapeHtml(p.project_name)}</strong><div class="sub">${escapeHtml(p.description || '')}</div>`,
          escapeHtml(p.project_type),
          badge(p.display_status),
          escapeHtml(p.display_date)
        ],
        actions: `
          <button type="button" class="mini-btn" data-edit-project="${p.project_id}">Edit</button>
          <button type="button" class="mini-btn" data-del-entity="projects:${p.project_id}">Remove</button>
        `
      }))
    };
  }
  if (k === 'requirements') {
    return {
      headers: ['ID', 'REQUIREMENT', 'TEAM / PROJECT', 'QUANTITY', 'WORKFLOW STATUS', 'ACTIONS'],
      rows: state.requirements.map(r => {
        const missing = r.ai_analysis?.missing_information?.length
          ? `<div class="sub" style="color:var(--warn)">Missing: ${escapeHtml(r.ai_analysis.missing_information.join(', '))}</div>`
          : '';
        return {
          cells: [
            `<strong>${escapeHtml(r.code)}</strong>`,
            `<strong>${escapeHtml(r.item_name)}</strong>${missing}`,
            `${escapeHtml(r.team_name)}<div class="sub">${escapeHtml(r.project_name)}</div>`,
            escapeHtml(r.quantity_display),
            badge(r.workflow_label || r.status)
          ],
          actions: `
            <button type="button" class="mini-btn" data-ai-analyze="${r.requirement_id}">Analyze</button>
            <button type="button" class="mini-btn" data-ai-research="${r.requirement_id}">Research</button>
            <button type="button" class="mini-btn" data-del-entity="requirements:${r.requirement_id}">Remove</button>
          `
        };
      })
    };
  }
  if (k === 'teams') {
    return {
      headers: ['ID', 'TEAM', 'MEMBERS', 'PROJECT / FOCUS', 'ACTIONS'],
      rows: state.teams.map(t => ({
        cells: [
          `<strong>${escapeHtml(t.code)}</strong>`,
          `<strong>${escapeHtml(t.team_name)}</strong>`,
          escapeHtml(t.members_label),
          `${escapeHtml(t.project_name || '')}${t.description ? ` — ${escapeHtml(t.description)}` : ''}`
        ],
        actions: `<button type="button" class="mini-btn" data-del-entity="teams:${t.team_id}">Remove</button>`
      }))
    };
  }
  if (k === 'suppliers') {
    return {
      headers: ['ID', 'SUPPLIER', 'CATEGORY / WEB', 'CONTACT', 'VERIFICATION', 'ACTIONS'],
      rows: state.suppliers.map(s => ({
        cells: [
          `<strong>${escapeHtml(s.code)}</strong>`,
          `<strong>${escapeHtml(s.supplier_name)}</strong>`,
          `${escapeHtml(s.category)}${s.website ? `<div class="sub"><a href="${escapeHtml(s.website)}" target="_blank" rel="noopener" style="color:var(--teal)">${escapeHtml(s.website)}</a></div>` : ''}`,
          escapeHtml(s.email || s.phone || '—'),
          badge(s.display_status)
        ],
        actions: `<button type="button" class="mini-btn" data-del-entity="suppliers:${s.supplier_id}">Remove</button>`
      }))
    };
  }
  if (k === 'quotations') {
    return {
      headers: ['ID', 'SUPPLIER & PRODUCT', 'REQUIREMENT', 'QUOTED PRICE', 'VERIFICATION / SOURCE', 'ACTIONS'],
      rows: state.quotations.map(q => ({
        cells: [
          `<strong>${escapeHtml(q.code)}</strong>`,
          `<strong>${escapeHtml(q.supplier_name)}</strong><div class="sub">${escapeHtml(q.product_name)}</div>`,
          escapeHtml(q.requirement_code),
          `<strong>${escapeHtml(q.formatted_price)}</strong>`,
          `${badge(q.verification_label)}${q.source_url ? `<div class="sub"><a href="${escapeHtml(q.source_url)}" target="_blank" rel="noopener" style="color:var(--teal)">View source ↗</a></div>` : ''}`
        ],
        actions: `
          <button type="button" class="mini-btn" data-ask-quote="${escapeHtml(q.requirement_code || q.requirement_id || '')}">AI Compare</button>
          <button type="button" class="mini-btn" data-del-entity="quotations:${q.quotation_id}">Remove</button>
        `
      }))
    };
  }
  // requisitions
  return {
    headers: ['ID', 'ITEM / SUMMARY', 'REQUESTING TEAMS', 'ESTIMATED TOTAL', 'STATUS', 'ACTIONS'],
    rows: state.requisitions.map(r => {
      const canReview = ['admin', 'approver', 'project_manager'].includes(currentUser?.role);
      const isPending = /pending|draft/i.test(r.status);
      const approveBtns = canReview && isPending
        ? `<button type="button" class="mini-btn approve" data-approve-req="${r.code}">Approve</button>
           <button type="button" class="mini-btn" data-reject-req="${r.code}">Reject</button>`
        : '';
      return {
        cells: [
          `<strong>${escapeHtml(r.code)}</strong>`,
          `<strong>${escapeHtml(r.summary_title)}</strong>${r.approver_name ? `<div class="sub">Reviewed by ${escapeHtml(r.approver_name)}</div>` : ''}`,
          escapeHtml(r.requesting_team),
          `<strong>${escapeHtml(r.formatted_total)}</strong>`,
          badge(r.display_status)
        ],
        actions: `
          ${approveBtns}
          <button type="button" class="mini-btn" data-dl-pdf="${r.code}">PDF</button>
          <button type="button" class="mini-btn" data-dl-excel="${r.code}">Excel</button>
        `
      };
    })
  };
}

function table(k) {
  const cfg = getTableConfig(k);
  const rowsHtml = cfg.rows.length
    ? cfg.rows.map(r => `<tr>${r.cells.map(c => `<td>${c}</td>`).join('')}<td>${r.actions}</td></tr>`).join('')
    : `<tr><td colspan="${cfg.headers.length}" class="sub">No ${k} found yet. Click "+ Add ${k.slice(0, -1)}" to create one.</td></tr>`;

  const extraHeadBtns = k === 'requirements'
    ? `<button type="button" class="secondary" id="consolidateBtn">✧ Consolidate Compatible</button>`
    : k === 'requisitions'
      ? `<button type="button" class="secondary" id="generateReqnBtn">✧ Generate Consolidated</button>`
      : '';

  const consolidationBanner = k === 'requirements' && state.consolidations.length
    ? `<div class="panel" style="margin-top:16px">
         <div class="panelhead">
           <div><h3>Consolidated Team Breakdown</h3><p class="sub">Compatible requests combined across teams while preserving original submissions</p></div>
           ${badge(`${state.consolidations.length} group(s)`)}
         </div>
         <div class="tablewrap">
           <table>
             <thead><tr><th>COMPONENT</th><th>COMBINED QTY</th><th>TEAM BREAKDOWN</th><th>ESTIMATED COST</th><th>COMPATIBILITY</th></tr></thead>
             <tbody>
               ${state.consolidations.map(c => `
                 <tr>
                   <td><strong>${escapeHtml(c.normalized_item)}</strong></td>
                   <td><strong>${c.combined_quantity} ${escapeHtml(c.unit)}</strong></td>
                   <td>${(c.team_breakdown || []).map(tb => `${escapeHtml(tb.team)}: ${tb.quantity}`).join(' · ')}</td>
                   <td>${c.estimated_total != null ? escapeHtml(formatPkr(c.estimated_total)) : 'Needs Quote'}</td>
                   <td>${badge(c.compatibility_status)}</td>
                 </tr>
               `).join('')}
             </tbody>
           </table>
         </div>
       </div>`
    : '';

  return `
    <div class="panel">
      <div class="panelhead">
        <div>
          <h3>${names[k]} directory</h3>
          <p class="sub">Manage and track ${k} in MySQL workspace</p>
        </div>
        <div class="heading-btns">
          ${extraHeadBtns}
          <button type="button" class="primary" data-create="${k}">＋ Add ${k.slice(0, -1)}</button>
        </div>
      </div>
      <div class="toolbar">
        <input id="filter" class="filter" placeholder="Search ${k}...">
        <span class="sub">${cfg.rows.length} records</span>
      </div>
      <div class="tablewrap">
        <table>
          <thead><tr>${cfg.headers.map(x => `<th>${x}</th>`).join('')}</tr></thead>
          <tbody id="tbody">${rowsHtml}</tbody>
        </table>
      </div>
    </div>
    ${consolidationBanner}
  `;
}

function dashboard() {
  const kpisData = state.dashboard?.kpis || {};
  const kpis = [
    ['Active projects', String(kpisData.projects_count ?? state.projects.length).padStart(2, '0'), 'Live database count'],
    ['Open requirements', String(kpisData.requirements_count ?? state.requirements.length).padStart(2, '0'), `Across ${kpisData.teams_count ?? state.teams.length} teams`],
    ['Pending requisitions', String(kpisData.pending_requisitions_count ?? 0).padStart(2, '0'), (kpisData.pending_requisitions_count || 0) ? 'Needs human approval' : 'All caught up'],
    ['Total requisition value', kpisData.formatted_total_value || formatPkr(0), `${kpisData.suppliers_count ?? state.suppliers.length} registered suppliers`]
  ];

  const months = state.dashboard?.chart_months || [
    { label: 'Jul', req_pct: 20, rqn_pct: 12 },
    { label: 'Aug', req_pct: 20, rqn_pct: 12 },
    { label: 'Sep', req_pct: 20, rqn_pct: 12 },
    { label: 'Oct', req_pct: 20, rqn_pct: 12 },
    { label: 'Nov', req_pct: 20, rqn_pct: 12 },
    { label: 'Dec', req_pct: 40, rqn_pct: 25 }
  ];

  const aiBadge = state.agentStatus?.gemini_configured
    ? `Gemini (${state.agentStatus.model})`
    : 'ADK 5-Agent Engine';

  return `
    <div class="stats">
      ${kpis.map(x => `<div class="stat"><label>${escapeHtml(x[0])}</label><strong>${escapeHtml(x[1])}</strong><div class="muted">${escapeHtml(x[2])}</div></div>`).join('')}
    </div>
    <div class="grid">
      <div>
        <div class="panel">
          <div class="panelhead">
            <div><h3>Procurement activity</h3><p class="sub">Requirements and requisitions over the last 6 months</p></div>
            ${badge('Live DB')}
          </div>
          <div class="bars">
            ${months.map(m => `<div class="bargrp" title="${escapeHtml(m.label)}: ${m.requirements || 0} reqs, ${m.requisitions || 0} rqns"><div class="bar" style="height:${m.req_pct}%"></div><div class="bar alt" style="height:${m.rqn_pct}%"></div></div>`).join('')}
          </div>
          <div class="months">${months.map(m => `<span>${escapeHtml(m.label)}</span>`).join('')}</div>
        </div>
        <div class="panel">
          <div class="panelhead"><h3>Recent requisitions</h3><a data-go="requisitions">View all →</a></div>
          <div class="tablewrap">
            <table>
              <thead><tr><th>REQUEST</th><th>VALUE</th><th>STATUS</th></tr></thead>
              <tbody>${state.requisitions.slice(0, 5).map(r => `<tr><td><strong>${escapeHtml(r.summary_title)}</strong></td><td>${escapeHtml(r.formatted_total)}</td><td>${badge(r.display_status)}</td></tr>`).join('') || '<tr><td colspan="3" class="sub">No requisitions yet.</td></tr>'}</tbody>
            </table>
          </div>
        </div>
      </div>
      <div>
        <div class="panel">
          <div class="panelhead"><h3>Recent activity</h3><a data-go="activity">Full log →</a></div>
          ${state.activity.slice(0, 4).map(a => `<div class="activity"><i class="dot"></i><div><b>${escapeHtml(a.text)}</b><p>Database audit trail</p></div><time>${escapeHtml(a.time)}</time></div>`).join('') || '<p class="sub">No recent activity logged.</p>'}
        </div>
        <div class="panel">
          <div class="panelhead"><h3>AI Procurement Agent</h3>${badge(aiBadge)}</div>
          <p class="sub" style="margin:0 0 12px">Run the 5-agent Google ADK workflow to analyze requirements, research Pakistani suppliers, compare specs, consolidate team requests, and prepare PDF/Excel requisitions.</p>
          <button type="button" class="primary" data-go="ai-workspace">Launch AI Agent →</button>
        </div>
      </div>
    </div>
  `;
}

/* ---------- AI Agent Workspace (Google ADK Backend) ---------- */
function renderMessages() {
  const box = $('#messages');
  if (!box) return;
  box.innerHTML = chatHistory.map((m, idx) => {
    if (m.role === 'user') {
      return `<div class="bubble user">${escapeHtml(m.text)}</div>`;
    }
    const traceHtml = m.trace?.length
      ? `<div class="agent-trace">${m.trace.map(t => `<div class="trace-step"><span class="trace-tag">${escapeHtml(t.step)}</span><span>${escapeHtml(t.detail)}</span></div>`).join('')}</div>`
      : '';
    const actionsHtml = m.actions?.length
      ? `<div class="agent-actions">${m.actions.map((a, aIdx) => `<button type="button" class="mini-btn ${a.type === 'approve' ? 'approve' : ''}" data-agent-act="${idx}:${aIdx}">${escapeHtml(a.label)}</button>`).join('')}</div>`
      : '';
    return `<div class="bubble">${traceHtml}<div>${m.html}</div>${actionsHtml}</div>`;
  }).join('');
  box.scrollTop = box.scrollHeight;
}

async function sendAgentQuery(raw) {
  const input = $('#chatInput');
  const q = (raw || (input ? input.value : '')).trim();
  if (!q) return;
  if (input && !raw) input.value = '';

  chatHistory.push({ role: 'user', text: q });
  const pendingIdx = chatHistory.length;
  chatHistory.push({
    role: 'agent',
    trace: [{ step: 'RUNNING', detail: 'Executing Google ADK procurement workflow on Flask backend...' }],
    html: 'Analyzing workspace data and coordinating agents...',
    actions: []
  });
  renderMessages();

  try {
    const projectId = state.projects[0]?.project_id || null;
    const res = await apiRequest('/agents/chat', {
      method: 'POST',
      body: JSON.stringify({ query: q, project_id: projectId })
    });
    chatHistory[pendingIdx] = {
      role: 'agent',
      trace: res.trace || [],
      html: formatSimpleMarkdown(res.message || 'Done.'),
      actions: res.actions || []
    };
    await refreshWorkspaceData();
  } catch (err) {
    chatHistory[pendingIdx] = {
      role: 'agent',
      trace: [{ step: 'ERROR', detail: err.message }],
      html: escapeHtml(err.message),
      actions: []
    };
  }
  renderMessages();
}

function ai() {
  const liveGemini = Boolean(state.agentStatus?.gemini_configured);
  return `
    <div class="ai">
      <div class="panel chat">
        <div class="panelhead">
          <div>
            <h3>RoboReq Autonomous Agent</h3>
            <p class="sub">Google ADK 5-Agent Pipeline connected to Flask &amp; MySQL</p>
          </div>
          ${badge(liveGemini ? `Gemini + ADK (${state.agentStatus.model})` : 'ADK Tool Pipeline')}
        </div>
        <div class="messages" id="messages"></div>
        <div class="chatrow">
          <input id="chatInput" class="chatinput" placeholder="Ask agent: e.g. 'Run full 5-agent procurement workflow' or 'Consolidate team requirements'">
          <button type="button" id="send" class="primary">Run Agent ↗</button>
        </div>
      </div>

      <div class="panel">
        <h3>Agent Quick Commands</h3>
        ${[
          'Audit pending requisitions and total PKR exposure',
          'Analyze project requirements for missing specifications',
          'Research Pakistani suppliers for project requirements',
          'Compare supplier quotations',
          'Consolidate compatible team requirements',
          'Run full 5-agent procurement workflow'
        ].map(s => `<button type="button" class="suggestion">${s} →</button>`).join('')}

        <div class="agent-mode-box">
          <strong style="font-size:12px">5 Specialized ADK Agents</strong>
          <div class="agent-tools-list">
            <span class="tool-pill">1. RequirementAnalysis</span>
            <span class="tool-pill">2. SupplierResearch</span>
            <span class="tool-pill">3. ProductComparison</span>
            <span class="tool-pill">4. Consolidation</span>
            <span class="tool-pill">5. RequisitionPDF/XLSX</span>
          </div>
          <p class="sub" style="margin:10px 0 0">
            ${liveGemini
              ? `Live Google Gemini (${escapeHtml(state.agentStatus.model)}) + Google ADK configured securely on backend.`
              : 'Running Google ADK deterministic tool pipeline. Configure GEMINI_API_KEY in backend .env to enable live LLM reasoning.'}
          </p>
        </div>
      </div>
    </div>
  `;
}

function settingsView() {
  const apiUrl = getApiBaseUrl();
  const liveGemini = Boolean(state.agentStatus?.gemini_configured);
  return `
    <div class="panel">
      <h3>Workspace &amp; Backend Settings</h3>
      <div class="two">
        <div class="field">
          <label>Workspace / Organization name
            <input id="settingWsName" value="${escapeHtml(state.settings.workspaceName)}">
          </label>
        </div>
        <div class="field">
          <label>Default currency
            <select id="settingCurrency">
              <option ${state.settings.currency.includes('PKR') ? 'selected' : ''}>PKR — Pakistani Rupee</option>
              <option ${state.settings.currency.includes('USD') ? 'selected' : ''}>USD — US Dollar</option>
            </select>
          </label>
        </div>
      </div>
      <div class="field">
        <label>Backend API Base URL (Flask / Cloud Run)
          <input id="settingApiUrl" type="url" value="${escapeHtml(apiUrl)}" placeholder="https://your-service.run.app/api">
        </label>
      </div>
      <p class="sub">
        Database persistence: ${badge('MySQL / Flask API')} &nbsp;
        AI Backend: ${badge(liveGemini ? 'Gemini + ADK Connected' : 'ADK Tool Engine')}
      </p>
      <div class="actions" style="justify-content:flex-start;flex-wrap:wrap">
        <button type="button" id="saveSettings" class="primary">Save settings</button>
        <button type="button" id="refreshDataBtn" class="secondary">Sync workspace</button>
        <button type="button" id="settingsLogoutBtn" class="secondary">Sign out</button>
      </div>
    </div>
  `;
}

function render(k) {
  if (!names[k]) k = 'overview';
  currentPage = k;
  document.querySelectorAll('[data-page]').forEach(a => a.classList.toggle('active', a.dataset.page === k));
  $('#crumb').textContent = names[k];
  $('#title').textContent = k === 'overview'
    ? `Good afternoon, ${(currentUser?.full_name || currentUser?.name || 'Admin').split(' ')[0]} ✦`
    : names[k];
  $('#subtitle').textContent = k === 'overview'
    ? "Here's what's happening across your procurement workspace."
    : k === 'ai-workspace'
      ? 'Five-agent Google ADK procurement workflow with live database persistence.'
      : `Manage your ${names[k].toLowerCase()} in one place.`;

  if (k === 'overview') $('#view').innerHTML = dashboard();
  else if (['projects', 'requirements', 'teams', 'suppliers', 'quotations', 'requisitions'].includes(k)) $('#view').innerHTML = table(k);
  else if (k === 'ai-workspace') {
    $('#view').innerHTML = ai();
    renderMessages();
  } else if (k === 'activity') {
    $('#view').innerHTML = `<div class="panel"><h3>Workspace &amp; Agent Activity</h3>${state.activity.map(a => `<div class="activity"><i class="dot"></i><div><b>${escapeHtml(a.text)}</b></div><time>${escapeHtml(a.time)}</time></div>`).join('') || '<p class="sub">No activity logged yet.</p>'}</div>`;
  } else {
    $('#view').innerHTML = settingsView();
  }
}

/* ---------- Modal Forms & Global Search ---------- */
function openForm(k, editProject = null) {
  activeFormType = k;
  editingProjectId = editProject ? editProject.project_id : null;
  $('#modalTitle').textContent = editProject ? `Edit ${editProject.code}` : 'Add ' + k.slice(0, -1);

  const projectOpts = state.projects.map(p => `<option value="${p.project_id}">${escapeHtml(p.project_name)}</option>`).join('');
  const teamOpts = state.teams.map(t => `<option value="${t.team_id}">${escapeHtml(t.team_name)} (${escapeHtml(t.project_name || '')})</option>`).join('');
  const reqOpts = state.requirements.map(r => `<option value="${r.requirement_id}">${escapeHtml(r.code)} — ${escapeHtml(r.item_name)}</option>`).join('');

  let html = '';
  if (k === 'projects') {
    html = `
      <div class="field"><label>Project name <input name="project_name" value="${escapeHtml(editProject?.project_name || '')}" required></label></div>
      <div class="two">
        <div class="field"><label>Project type / Department <input name="project_type" value="${escapeHtml(editProject?.project_type || 'Robotics')}" required></label></div>
        <div class="field"><label>Status <select name="status">
          ${['draft', 'active', 'completed', 'archived'].map(st => `<option value="${st}" ${editProject?.status === st ? 'selected' : ''}>${st}</option>`).join('')}
        </select></label></div>
      </div>
      <div class="field"><label>Target date <input name="end_date" type="date" value="${escapeHtml(editProject?.end_date || '')}"></label></div>
      <div class="field"><label>Description <textarea name="description">${escapeHtml(editProject?.description || '')}</textarea></label></div>
    `;
  } else if (k === 'teams') {
    html = `
      <div class="field"><label>Project <select name="project_id" required>${projectOpts || '<option value="">Create a project first</option>'}</select></label></div>
      <div class="field"><label>Team name <input name="team_name" placeholder="e.g. Team A — MechaStriker" required></label></div>
      <div class="field"><label>Description / Focus <textarea name="description" placeholder="Team focus or components"></textarea></label></div>
    `;
  } else if (k === 'requirements') {
    html = `
      <div class="field"><label>Submitting Team <select name="team_id" required>${teamOpts || '<option value="">Create a team first</option>'}</select></label></div>
      <div class="field"><label>Product / Component Name <input name="item_name" placeholder="e.g. 12V 300RPM DC Gear Motor" required></label></div>
      <div class="two">
        <div class="field"><label>Quantity <input name="quantity" type="number" step="0.01" min="0.01" value="1" required></label></div>
        <div class="field"><label>Unit <input name="unit" value="units" required></label></div>
      </div>
      <div class="field"><label>Technical Specifications &amp; Intended Use <textarea name="description" placeholder="Voltage, RPM, torque, dimensions, intended use"></textarea></label></div>
      <div class="field"><label>Reference note / link (optional) <input name="reference_note" placeholder="Datasheet or reference URL"></label></div>
    `;
  } else if (k === 'suppliers') {
    html = `
      <div class="field"><label>Supplier name <input name="supplier_name" placeholder="e.g. HallRoad.org" required></label></div>
      <div class="two">
        <div class="field"><label>Category <input name="category" value="Robotics & Electronics" required></label></div>
        <div class="field"><label>Email <input name="email" type="email" placeholder="sales@supplier.pk"></label></div>
      </div>
      <div class="two">
        <div class="field"><label>Phone <input name="phone" placeholder="+92-..."></label></div>
        <div class="field"><label>Website <input name="website" type="url" placeholder="https://..."></label></div>
      </div>
    `;
  } else if (k === 'quotations') {
    html = `
      <div class="field"><label>Supplier name <input name="supplier_name" placeholder="e.g. HallRoad.org" required></label></div>
      <div class="field"><label>Requirement <select name="requirement_id">${reqOpts}<option value="">General</option></select></label></div>
      <div class="two">
        <div class="field"><label>Unit Price (PKR) <input name="unit_price" type="number" min="0" step="0.01" required></label></div>
        <div class="field"><label>Source URL <input name="source_url" type="url" placeholder="https://..."></label></div>
      </div>
      <div class="field"><label>Notes <input name="notes" placeholder="Stock availability / delivery terms"></label></div>
    `;
  } else {
    html = `
      <div class="field"><label>Project <select name="project_id">${projectOpts}</select></label></div>
      <div class="field"><label>Item / Service <input name="item_name" required></label></div>
      <div class="two">
        <div class="field"><label>Requesting team <input name="team" value="Procurement Team" required></label></div>
        <div class="field"><label>Estimated amount (PKR) <input name="estimated_amount" type="number" min="0" step="0.01" required></label></div>
      </div>
      <div class="field"><label>Justification <textarea name="justification"></textarea></label></div>
    `;
  }

  $('#fields').innerHTML = html;
  $('#backdrop').classList.add('show');
}

function openSearchModal() {
  $('#searchBackdrop').classList.add('show');
  const input = $('#globalSearchInput');
  input.value = '';
  renderSearchResults('');
  setTimeout(() => input.focus(), 50);
}

function renderSearchResults(q) {
  const query = q.trim().toLowerCase();
  const results = [];
  Object.entries(names).forEach(([key, label]) => {
    if (!query || label.toLowerCase().includes(query)) {
      results.push({ title: label, sub: 'Section', page: key });
    }
  });
  if (query) {
    state.projects.forEach(p => {
      if (`${p.code} ${p.project_name}`.toLowerCase().includes(query)) results.push({ title: `${p.code} — ${p.project_name}`, sub: 'Projects', page: 'projects' });
    });
    state.requirements.forEach(r => {
      if (`${r.code} ${r.item_name} ${r.team_name}`.toLowerCase().includes(query)) results.push({ title: `${r.code} — ${r.item_name}`, sub: 'Requirements', page: 'requirements' });
    });
    state.suppliers.forEach(s => {
      if (`${s.code} ${s.supplier_name}`.toLowerCase().includes(query)) results.push({ title: `${s.code} — ${s.supplier_name}`, sub: 'Suppliers', page: 'suppliers' });
    });
    state.quotations.forEach(qItem => {
      if (`${qItem.code} ${qItem.supplier_name} ${qItem.product_name}`.toLowerCase().includes(query)) results.push({ title: `${qItem.code} — ${qItem.supplier_name} (${qItem.formatted_price})`, sub: 'Quotations', page: 'quotations' });
    });
    state.requisitions.forEach(rq => {
      if (`${rq.code} ${rq.summary_title}`.toLowerCase().includes(query)) results.push({ title: `${rq.code} — ${rq.summary_title}`, sub: 'Requisitions', page: 'requisitions' });
    });
  }
  $('#searchResults').innerHTML = results.length
    ? results.slice(0, 12).map(r => `<button type="button" class="search-item" data-search-go="${r.page}"><span>${escapeHtml(r.title)}</span><small>${escapeHtml(r.sub)}</small></button>`).join('')
    : '<p class="sub">No matching records or sections found.</p>';
}

function copyText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => toast('Copied to clipboard!')).catch(() => fallbackCopy(text));
  } else {
    fallbackCopy(text);
  }
}

function fallbackCopy(text) {
  const ta = document.createElement('textarea');
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand('copy'); toast('Copied to clipboard!'); } catch { toast('Copy failed.'); }
  ta.remove();
}

/* ---------- Event Listeners ---------- */
document.addEventListener('click', async e => {
  const navLink = e.target.closest('[data-page]');
  if (navLink) {
    e.preventDefault();
    render(navLink.dataset.page);
    $('#sidebar').classList.remove('open');
    $('#sidebarBackdrop').classList.remove('show');
    return;
  }

  const createBtn = e.target.closest('[data-create]');
  if (createBtn) return openForm(createBtn.dataset.create);

  const editProjBtn = e.target.closest('[data-edit-project]');
  if (editProjBtn) {
    const pid = Number(editProjBtn.dataset.editProject);
    const proj = state.projects.find(p => p.project_id === pid);
    if (proj) openForm('projects', proj);
    return;
  }

  const goBtn = e.target.closest('[data-go]');
  if (goBtn) return render(goBtn.dataset.go);

  const searchGo = e.target.closest('[data-search-go]');
  if (searchGo) {
    $('#searchBackdrop').classList.remove('show');
    return render(searchGo.dataset.searchGo);
  }

  const approveBtn = e.target.closest('[data-approve-req]');
  if (approveBtn) {
    try {
      await apiRequest('/requisitions/approve', {
        method: 'POST',
        body: JSON.stringify({ requisition_id: approveBtn.dataset.approveReq, decision: 'approve' })
      });
      await refreshWorkspaceData();
      toast(`Approved ${approveBtn.dataset.approveReq}`);
      render(currentPage);
    } catch (err) { toast(err.message); }
    return;
  }

  const rejectBtn = e.target.closest('[data-reject-req]');
  if (rejectBtn) {
    try {
      await apiRequest('/requisitions/approve', {
        method: 'POST',
        body: JSON.stringify({ requisition_id: rejectBtn.dataset.rejectReq, decision: 'reject' })
      });
      await refreshWorkspaceData();
      toast(`Rejected ${rejectBtn.dataset.rejectReq}`);
      render(currentPage);
    } catch (err) { toast(err.message); }
    return;
  }

  const dlPdfBtn = e.target.closest('[data-dl-pdf]');
  if (dlPdfBtn) {
    try {
      await downloadAuthenticatedFile(`/requisitions/${dlPdfBtn.dataset.dlPdf}/pdf`, `${dlPdfBtn.dataset.dlPdf}.pdf`);
    } catch (err) { toast(err.message); }
    return;
  }

  const dlExcelBtn = e.target.closest('[data-dl-excel]');
  if (dlExcelBtn) {
    try {
      await downloadAuthenticatedFile(`/requisitions/${dlExcelBtn.dataset.dlExcel}/excel`, `${dlExcelBtn.dataset.dlExcel}.xlsx`);
    } catch (err) { toast(err.message); }
    return;
  }

  const analyzeBtn = e.target.closest('[data-ai-analyze]');
  if (analyzeBtn) {
    analyzeBtn.disabled = true;
    toast('Running Agent 1 (Requirement Analysis)...');
    try {
      const res = await apiRequest('/agents/analyze', {
        method: 'POST',
        body: JSON.stringify({ requirement_id: Number(analyzeBtn.dataset.aiAnalyze) })
      });
      await refreshWorkspaceData();
      toast(`Analyzed ${res.analyzed_count} requirement(s).`);
      render('requirements');
    } catch (err) { toast(err.message); }
    return;
  }

  const researchBtn = e.target.closest('[data-ai-research]');
  if (researchBtn) {
    researchBtn.disabled = true;
    toast('Running Agent 2 (Pakistani Supplier Search)...');
    try {
      const res = await apiRequest('/agents/research', {
        method: 'POST',
        body: JSON.stringify({ requirement_id: Number(researchBtn.dataset.aiResearch) })
      });
      await refreshWorkspaceData();
      toast(`Saved ${res.saved_quotations?.length || 0} supplier quotation(s).`);
      render('quotations');
    } catch (err) { toast(err.message); }
    return;
  }

  if (e.target.id === 'consolidateBtn') {
    e.target.disabled = true;
    toast('Running Agent 4 (Team Request Consolidation)...');
    try {
      const res = await apiRequest('/agents/consolidate', {
        method: 'POST',
        body: JSON.stringify({ project_id: state.projects[0]?.project_id })
      });
      await refreshWorkspaceData();
      toast(`Consolidated into ${res.consolidated_groups?.length || 0} group(s).`);
      render('requirements');
    } catch (err) { toast(err.message); }
    return;
  }

  if (e.target.id === 'generateReqnBtn') {
    e.target.disabled = true;
    toast('Running Agent 5 (Generating Requisition & PDF/Excel)...');
    try {
      const res = await apiRequest('/requisitions/generate', {
        method: 'POST',
        body: JSON.stringify({ project_id: state.projects[0]?.project_id })
      });
      await refreshWorkspaceData();
      toast(`Generated ${res.requisition.code}!`);
      render('requisitions');
    } catch (err) { toast(err.message); }
    return;
  }

  const askQuoteBtn = e.target.closest('[data-ask-quote]');
  if (askQuoteBtn) {
    render('ai-workspace');
    return sendAgentQuery(`Compare supplier quotations for ${askQuoteBtn.dataset.askQuote}`);
  }

  const delBtn = e.target.closest('[data-del-entity]');
  if (delBtn) {
    const [cat, id] = delBtn.dataset.delEntity.split(':');
    try {
      await apiRequest(`/${cat}/${id}`, { method: 'DELETE' });
      await refreshWorkspaceData();
      toast('Record removed.');
      render(currentPage);
    } catch (err) { toast(err.message); }
    return;
  }

  const agentAct = e.target.closest('[data-agent-act]');
  if (agentAct) {
    const [mIdx, aIdx] = agentAct.dataset.agentAct.split(':').map(Number);
    const act = chatHistory[mIdx]?.actions?.[aIdx];
    if (!act) return;
    if (act.type === 'approve') {
      try {
        await apiRequest('/requisitions/approve', {
          method: 'POST',
          body: JSON.stringify({ requisition_id: act.id, decision: 'approve' })
        });
        await refreshWorkspaceData();
        toast(`Approved ${act.id}`);
        render(currentPage);
      } catch (err) { toast(err.message); }
    } else if (act.type === 'download_pdf') {
      try { await downloadAuthenticatedFile(`/requisitions/${act.id}/pdf`, `${act.id}.pdf`); } catch (err) { toast(err.message); }
    } else if (act.type === 'download_excel') {
      try { await downloadAuthenticatedFile(`/requisitions/${act.id}/excel`, `${act.id}.xlsx`); } catch (err) { toast(err.message); }
    } else if (act.type === 'nav') {
      render(act.page);
    } else if (act.type === 'copy') {
      copyText(act.text);
    } else if (act.type === 'prompt') {
      sendAgentQuery(act.text);
    }
    return;
  }

  if (e.target.classList.contains('suggestion')) {
    return sendAgentQuery(e.target.textContent.replace(' →', ''));
  }
  if (e.target.id === 'send') return sendAgentQuery();
  if (e.target.id === 'saveSettings') {
    const wsName = $('#settingWsName').value.trim() || 'RoboReq Workspace';
    state.settings.currency = $('#settingCurrency').value;
    safeStorage.set(STORAGE_KEYS.currency, state.settings.currency, true);
    const newApiUrl = $('#settingApiUrl').value.trim().replace(/\/+$/, '');
    if (newApiUrl) safeStorage.set(STORAGE_KEYS.apiUrl, newApiUrl, true);
    else safeStorage.remove(STORAGE_KEYS.apiUrl);

    try {
      await apiRequest('/organizations/current', {
        method: 'PUT',
        body: JSON.stringify({ name: wsName })
      });
      state.settings.workspaceName = wsName;
      $('#workspaceNameLabel').textContent = wsName;
      await refreshWorkspaceData();
      toast('Settings saved to database.');
    } catch (err) {
      toast(err.message);
    }
    return render('settings');
  }
  if (e.target.id === 'refreshDataBtn') {
    await refreshWorkspaceData();
    toast('Workspace synced with database.');
    return render('settings');
  }
  if (e.target.id === 'settingsLogoutBtn') return signOut();
});

$('#create').addEventListener('click', () => openForm('requisitions'));
function closeFormModal() {
  editingProjectId = null;
  $('#backdrop').classList.remove('show');
}
$('#close').addEventListener('click', closeFormModal);
$('#cancel').addEventListener('click', closeFormModal);
$('#backdrop').addEventListener('click', e => {
  if (e.target === $('#backdrop')) closeFormModal();
});
$('#closeSearch').addEventListener('click', () => $('#searchBackdrop').classList.remove('show'));
$('#search').addEventListener('click', openSearchModal);
$('#quickAgentBtn').addEventListener('click', () => render('ai-workspace'));
$('#openAgentHeadingBtn').addEventListener('click', () => {
  render('ai-workspace');
  sendAgentQuery('Audit pending requisitions and total PKR exposure');
});

$('#form').addEventListener('submit', async e => {
  e.preventDefault();
  const payload = Object.fromEntries(new FormData(e.target));
  try {
    if (activeFormType === 'projects' && editingProjectId) {
      await apiRequest(`/projects/${editingProjectId}`, {
        method: 'PUT',
        body: JSON.stringify(payload)
      });
      toast('Project updated.');
    } else {
      await apiRequest(`/${activeFormType}`, {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      toast(`Added ${activeFormType.slice(0, -1)} to database.`);
    }
    editingProjectId = null;
    $('#backdrop').classList.remove('show');
    await refreshWorkspaceData();
    render(activeFormType);
  } catch (err) {
    toast(err.message);
  }
});

document.addEventListener('input', e => {
  if (e.target.id === 'filter') {
    const q = e.target.value.toLowerCase();
    document.querySelectorAll('#tbody tr').forEach(r => {
      r.style.display = r.textContent.toLowerCase().includes(q) ? '' : 'none';
    });
  }
  if (e.target.id === 'globalSearchInput') {
    renderSearchResults(e.target.value);
  }
});

document.addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.id === 'chatInput') sendAgentQuery();
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    if (!$('#appShell').hidden) {
      e.preventDefault();
      openSearchModal();
    }
  }
  if (e.key === 'Escape') {
    $('#backdrop').classList.remove('show');
    $('#searchBackdrop').classList.remove('show');
    $('#sidebar').classList.remove('open');
    $('#sidebarBackdrop').classList.remove('show');
  }
});

$('#menu').addEventListener('click', () => {
  $('#sidebar').classList.toggle('open');
  $('#sidebarBackdrop').classList.toggle('show');
});

$('#closeSidebar').addEventListener('click', () => {
  $('#sidebar').classList.remove('open');
  $('#sidebarBackdrop').classList.remove('show');
});

$('#sidebarBackdrop').addEventListener('click', () => {
  $('#sidebar').classList.remove('open');
  $('#sidebarBackdrop').classList.remove('show');
});

/* ---------- Bootstrap Session ---------- */
(async function init() {
  const token = safeStorage.get(STORAGE_KEYS.token);
  if (token) {
    try {
      const res = await apiRequest('/me');
      if (res && res.user) {
        return enterWorkspace(res.user);
      }
    } catch {
      signOut(false);
    }
  }
})();
