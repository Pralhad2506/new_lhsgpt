/**
 * LHSGPT — script.js
 * ═══════════════════════════════════════════════════════════════════
 * Full frontend logic:
 *  • Auto user_ref_no detection (no login/register)
 *  • Per-tab session isolation (sessionStorage only)
 *  • Model switching (Groq / OpenAI / Anthropic) — all API calls use
 *    the selected provider/model for BOTH optimize and response
 *  • Optimize button (standalone, fills textarea)
 *  • Send → create/process session → show optimized badge + AI response
 *  • Edit & Re-optimize modal (old prompt shown, edit, re-send)
 *  • Diff / Compare modal (side-by-side original vs optimized)
 *  • Copy AI response
 *  • Dark / Light theme toggle
 *  • Log console (none/error/info/debug)
 *  • Refresh clears everything (sessionStorage)
 *  • Dashboard URL: http://IP:PORT/api/v1/dashboard
 * ═══════════════════════════════════════════════════════════════════
 */

'use strict';

/* ── Config ─────────────────────────────────────────────────────── */
const CFG = window.__CFG__ || {};
const API  = (CFG.backendUrl || '').replace(/\/$/, '');
const VER  = CFG.version || '1.0.0';

/* ── Provider defaults ───────────────────────────────────────────── */
const PROVIDERS = {
  groq      : { name:'Groq',      model:'llama-3.3-70b-versatile',       color:'var(--groq)' },
  openai    : { name:'OpenAI',    model:'gpt-4o',                         color:'var(--openai)' },
  anthropic : { name:'Anthropic', model:'claude-3-5-sonnet-20241022',     color:'var(--anthropic)' },
};

/* ── TAB-isolated state (sessionStorage, cleared on refresh) ─────── */
// Each browser tab gets its own sessionStorage — isolated by design.
// On refresh, sessionStorage is cleared so the tab starts fresh.
const TAB = (() => {
  const KEY = '__lhsgpt_tab__';
  function load() {
    try { return JSON.parse(sessionStorage.getItem(KEY) || 'null') || {}; }
    catch { return {}; }
  }
  function save(obj) {
    try { sessionStorage.setItem(KEY, JSON.stringify(obj)); }
    catch {}
  }
  return { load, save, KEY };
})();

/* ── Persistent settings (localStorage, survives refresh) ───────── */
const STORE = (() => {
  const KEY = '__lhsgpt_cfg__';
  function load() {
    try { return JSON.parse(localStorage.getItem(KEY) || 'null') || {}; }
    catch { return {}; }
  }
  function save(obj) {
    try { localStorage.setItem(KEY, JSON.stringify(obj)); }
    catch {}
  }
  return { load, save };
})();

/* ══════════════════════════════════════════════════════════════════
   APP OBJECT — single namespace
══════════════════════════════════════════════════════════════════ */
const App = (() => {

  /* ── Internal state ──────────────────────────────────────────── */
  let st = {
    // user / session
    userCode       : 'RO10',
    clientIp       : '0.0.0.0',
    clientBrowser  : detectBrowser(),
    appKey         : 'LHSGPT',
    groupCode      : 'LG',
    sessionId      : null,     // current tab's session_id
    userRefNo      : null,     // resolved from DB
    payloadCreated : false,    // track if payload was posted this tab

    // model
    provider       : 'groq',
    model          : 'llama-3.3-70b-versatile',
    customModel    : '',

    // ui
    theme          : 'dark',
    logLevel       : 'info',
    pending        : false,

    // per-tab message list (for sidebar history & edit)
    messages       : [],       // [{id, rawPrompt, optimizedPrompt, aiResponse, provider, model, tokens, hasFile, fileName, ts}]

    // diff modal data
    diffData       : { original:'', optimized:'' },
    editMsgId      : null,
  };

  /* ── Helpers ─────────────────────────────────────────────────── */
  function detectBrowser() {
    const ua = navigator.userAgent;
    const m  = ua.match(/(Chrome|Firefox|Safari|Edge|OPR)\/[\d.]+/);
    return m ? m[0] : 'Browser/unknown';
  }

  function ts() {
    return new Date().toISOString().replace('T', ' ').slice(0, 19);
  }

  function esc(s) {
    if (!s) return '';
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }

  function fmtTime(d) {
    return (d || new Date()).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  function uid() {
    return Math.random().toString(36).slice(2, 10);
  }

  /* ── Logging ─────────────────────────────────────────────────── */
  const LVL = { none: 0, error: 1, warn: 2, info: 3, success: 3, debug: 4 };

  function log(level, msg) {
    const settingLvl = LVL[st.logLevel] ?? 3;
    if (settingLvl === 0) return;
    if ((LVL[level] ?? 0) > settingLvl) return;

    const body = document.getElementById('logBody');
    if (!body) return;
    const t    = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    const pfx  = { info: 'ℹ', warn: '⚠', error: '✖', debug: '·', success: '✓' }[level] || '·';
    const line = document.createElement('div');
    line.className = `ll ${level}`;
    line.textContent = `[${t}] ${pfx} ${msg}`;
    body.appendChild(line);
    body.scrollTop = body.scrollHeight;

    if (level === 'error' && st.logLevel !== 'none') _showLog();
  }

  function _showLog() {
    document.getElementById('logConsole').classList.remove('hidden');
    document.getElementById('logFab').classList.add('hidden');
  }

  /* ── Persistence helpers ─────────────────────────────────────── */
  function _saveTab() {
    TAB.save({
      sessionId      : st.sessionId,
      userRefNo      : st.userRefNo,
      payloadCreated : st.payloadCreated,
      messages       : st.messages,
    });
  }

  function _loadTab() {
    const d = TAB.load();
    if (d.sessionId)      st.sessionId      = d.sessionId;
    if (d.userRefNo)      st.userRefNo      = d.userRefNo;
    if (d.payloadCreated) st.payloadCreated = d.payloadCreated;
    if (d.messages)       st.messages       = d.messages;
  }

  function _saveCfg() {
    STORE.save({
      userCode      : st.userCode,
      clientIp      : st.clientIp,
      clientBrowser : st.clientBrowser,
      appKey        : st.appKey,
      groupCode     : st.groupCode,
      provider      : st.provider,
      model         : st.model,
      customModel   : st.customModel,
      theme         : st.theme,
      logLevel      : st.logLevel,
    });
  }

  function _loadCfg() {
    const d = STORE.load();
    if (d.userCode)      st.userCode      = d.userCode;
    if (d.clientIp)      st.clientIp      = d.clientIp;
    if (d.clientBrowser) st.clientBrowser = d.clientBrowser;
    if (d.appKey)        st.appKey        = d.appKey;
    if (d.groupCode)     st.groupCode     = d.groupCode;
    if (d.provider)      st.provider      = d.provider;
    if (d.model)         st.model         = d.model;
    if (d.customModel)   st.customModel   = d.customModel;
    if (d.theme)         st.theme         = d.theme;
    if (d.logLevel)      st.logLevel      = d.logLevel;
  }

  /* ── Effective model ─────────────────────────────────────────── */
  function effectiveModel() {
    return st.customModel.trim() || st.model;
  }

  /* ── UI: Theme ───────────────────────────────────────────────── */
  function _applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    const moonSvg = `<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>`;
    const sunSvg  = `<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>`;
    const isDark  = theme === 'dark';

    document.querySelectorAll('.ico-moon').forEach(el => el.style.display = isDark ? '' : 'none');
    document.querySelectorAll('.ico-sun').forEach(el => el.style.display  = isDark ? 'none' : '');
  }

  /* ── UI: Provider switch ─────────────────────────────────────── */
  function _applyProviderUI() {
    const p     = st.provider;
    const pInfo = PROVIDERS[p];

    // Provider list
    ['groq', 'openai', 'anthropic'].forEach(k => {
      document.getElementById(`prov-${k}`)?.classList.toggle('active', k === p);
      const chk = document.getElementById(`chk-${k}`);
      if (chk) chk.classList.toggle('hidden', k !== p);
    });

    // Topbar pill
    const pulse = document.getElementById('modelPulse');
    const label = document.getElementById('modelPillLabel');
    if (pulse) { pulse.style.background = pInfo.color; pulse.style.boxShadow = `0 0 6px ${pInfo.color}`; }
    if (label) label.textContent = `${pInfo.name} · ${effectiveModel()}`;

    log('debug', `Provider UI → ${p}: ${effectiveModel()}`);
  }

  /* ── UI: User display ────────────────────────────────────────── */
  function _applyUserUI() {
    const code = st.userCode || 'AI';
    const av   = document.getElementById('userAvatar');
    const uc   = document.getElementById('userCodeDisplay');
    const ur   = document.getElementById('userRefDisplay');
    if (av) av.textContent = code.slice(0, 2).toUpperCase();
    if (uc) uc.textContent = code;
    if (ur) ur.textContent = st.userRefNo ? `ref: ${st.userRefNo}` : 'Lighthouse India';
  }

  /* ── UI: Tab history sidebar ─────────────────────────────────── */
  function _renderHistory() {
    const list  = document.getElementById('tabHistory');
    const count = document.getElementById('msgCount');
    if (!list) return;
    if (!st.messages.length) {
      list.innerHTML = '<div class="tab-empty">No messages yet</div>';
      if (count) count.textContent = '0 messages';
      return;
    }
    if (count) count.textContent = `${st.messages.length} message${st.messages.length !== 1 ? 's' : ''}`;
    list.innerHTML = st.messages.map((m, i) => {
      const tbCls = `${m.provider || 'groq'}-tb`;
      const t     = new Date(m.ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      return `<div class="tab-item" onclick="App.scrollToMsg('${m.id}')">
        <div class="tab-item-title">${esc(m.rawPrompt.slice(0, 42))}${m.rawPrompt.length > 42 ? '…' : ''}</div>
        <div class="tab-item-meta">
          <span>${t}</span>
          <span class="tb ${tbCls}">${m.provider || 'groq'}</span>
          ${m.hasFile ? '<span class="tb">📎</span>' : ''}
        </div>
      </div>`;
    }).join('');
  }

  /* ── DOM helpers ─────────────────────────────────────────────── */
  function hideWelcome() { document.getElementById('welcome')?.classList.add('hidden'); }
  function showWelcome() { document.getElementById('welcome')?.classList.remove('hidden'); }
  function scrollBottom() { const cw = document.getElementById('chatWin'); if (cw) setTimeout(() => cw.scrollTop = cw.scrollHeight, 60); }

  function addSysLine(text, cls = '') {
    const div = document.createElement('div');
    div.className = `sys-line ${cls}`;
    div.textContent = text;
    document.getElementById('messages')?.appendChild(div);
    scrollBottom();
  }

  function addTyping() {
    const div = document.createElement('div');
    div.className = 'typing-row';
    div.id = 'typingRow';
    div.innerHTML = `
      <div class="msg-av ai">AI</div>
      <div class="typing-bbl">
        <div class="t-dot"></div><div class="t-dot"></div><div class="t-dot"></div>
      </div>`;
    document.getElementById('messages')?.appendChild(div);
    scrollBottom();
    return div;
  }

  function removeTyping() { document.getElementById('typingRow')?.remove(); }

  /* ── Markdown renderer ────────────────────────────────────────── */
  function renderMd(text) {
    if (!text) return '';
    let t = esc(text);
    // code blocks
    t = t.replace(/```(\w*)\n?([\s\S]*?)```/g, (_, lang, code) =>
      `<pre><code>${code.trim()}</code></pre>`);
    t = t.replace(/`([^`\n]+)`/g, '<code>$1</code>');
    // headers
    t = t.replace(/^### (.+)$/gm, '<h3>$1</h3>')
         .replace(/^## (.+)$/gm,  '<h2>$1</h2>')
         .replace(/^# (.+)$/gm,   '<h1>$1</h1>');
    // bold / italic
    t = t.replace(/\*\*\*(.+?)\*\*\*/g, '<strong><em>$1</em></strong>')
         .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
         .replace(/\*(.+?)\*/g, '<em>$1</em>');
    // blockquote / hr
    t = t.replace(/^&gt; (.+)$/gm, '<blockquote>$1</blockquote>');
    t = t.replace(/^---$/gm, '<hr>');
    // lists
    t = t.replace(/^\s*[\*\-] (.+)$/gm, '<li>$1</li>');
    t = t.replace(/^\s*\d+\. (.+)$/gm,  '<li>$1</li>');
    // links
    t = t.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    // paragraphs
    t = t.split(/\n\n+/).map(p => p.startsWith('<') ? p : `<p>${p.replace(/\n/g, '<br>')}</p>`).join('');
    return t;
  }

  /* ── Message rendering ────────────────────────────────────────── */
  function _renderUserMsg(msgObj) {
    const { id, rawPrompt, optimizedPrompt, hasFile, fileName, provider, ts: msgTs } = msgObj;
    const code    = st.userCode || 'U';
    const timeStr = fmtTime(new Date(msgTs));
    const showOpt = optimizedPrompt && optimizedPrompt !== rawPrompt;

    const div = document.createElement('div');
    div.className  = 'msg-row user';
    div.id         = `msg-u-${id}`;
    div.dataset.id = id;
    div.innerHTML  = `
      <div class="msg-av usr">${esc(code).slice(0,2).toUpperCase()}</div>
      <div class="msg-body">
        <div class="msg-from">${esc(code)} · ${timeStr}</div>
        <div class="msg-bbl">${esc(rawPrompt)}</div>
        ${showOpt ? `
        <div class="opt-badge">
          <span class="opt-badge-icon">⚡</span>
          <span class="opt-badge-text"><strong>Optimized:</strong> ${esc(optimizedPrompt.slice(0, 180))}${optimizedPrompt.length > 180 ? '…' : ''}</span>
        </div>` : ''}
        ${hasFile ? `<div class="file-badge">📎 ${esc(fileName || 'File')} — context injected</div>` : ''}
        <div class="msg-actions">
          <button class="act-btn edit" onclick="App.openEdit('${id}')" title="Edit & re-send">
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
            Edit
          </button>
          ${showOpt ? `
          <button class="act-btn diff" onclick="App.openDiff('${id}')" title="Compare prompts">
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
            Compare
          </button>` : ''}
        </div>
      </div>`;
    document.getElementById('messages')?.appendChild(div);
  }

  function _renderAIMsg(msgObj) {
    const { id, aiResponse, provider: prov, model: mod, tokens, ts: msgTs } = msgObj;
    const timeStr  = fmtTime(new Date(msgTs));
    const tbCls    = `${prov || 'groq'}-tb`;

    const div = document.createElement('div');
    div.className  = 'msg-row ai';
    div.id         = `msg-a-${id}`;
    div.dataset.id = id;
    div.innerHTML  = `
      <div class="msg-av ai">AI</div>
      <div class="msg-body">
        <div class="msg-from">LHSGPT · ${timeStr}</div>
        <div class="msg-bbl">${renderMd(aiResponse)}</div>
        <div class="msg-meta">
          <span class="msg-time">${timeStr}</span>
          <span class="model-tag ${tbCls}">${esc(mod || '')}</span>
        </div>
        <div class="token-row">
          <span class="tk">↑ ${tokens?.in || 0}</span>
          <span class="tk">↓ ${tokens?.out || 0}</span>
          <span style="opacity:.6">tokens</span>
        </div>
        <div class="msg-actions">
          <button class="act-btn copy" onclick="App.copyMsg('${id}')" title="Copy response">
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
            Copy
          </button>
          <button class="act-btn edit" onclick="App.openEditFromAI('${id}')" title="Edit & re-send">
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
            Edit &amp; Retry
          </button>
        </div>
      </div>`;
    document.getElementById('messages')?.appendChild(div);
  }

  /* ── API: ensure payload ──────────────────────────────────────── */
  async function _ensurePayload() {
    if (st.payloadCreated) { log('debug', 'Payload already created this tab'); return; }
    try {
      const body = {
        payload_identifier: {
          calling_app_name : st.appKey,
          group_code       : st.groupCode,
          appkey           : st.appKey,
          user_code        : st.userCode,
          user_timestamp   : ts(),
          client_ip        : st.clientIp,
          client_hostname  : '',
          client_browser   : st.clientBrowser,
        },
        payload_data: {},
      };
      const r = await fetch(`${API}/api/v1/payload/`, {
        method  : 'POST',
        headers : { 'Content-Type': 'application/json' },
        body    : JSON.stringify(body),
      });
      const d = await r.json();
      if (d.success) {
        st.payloadCreated = true;
        log('success', `Payload created | user_code=${st.userCode}`);
      } else {
        log('warn', `Payload response: ${d.message}`);
      }
    } catch (e) {
      log('warn', `Payload skip: ${e.message}`);
    }
  }

  /* ── API: fetch user_ref_no via FRONTEND mode ─────────────────── */
  async function _fetchUserRefNo() {
    if (st.userRefNo) { log('debug', `user_ref_no cached: ${st.userRefNo}`); return st.userRefNo; }
    try {
      const body = {
        payload_identifier: {
          calling_app_name : st.appKey,
          group_code       : st.groupCode,
          appkey           : st.appKey,
          user_code        : st.userCode,
          user_timestamp   : ts(),
          client_ip        : st.clientIp,
          client_hostname  : '',
          client_browser   : st.clientBrowser,
        },
        payload_data: { mode: 'FRONTEND' },
      };
      const r = await fetch(`${API}/api/v1/json-response/process`, {
        method  : 'POST',
        headers : { 'Content-Type': 'application/json' },
        body    : JSON.stringify(body),
      });
      const d = await r.json();
      if (d.success && d.data?.user_ref_no) {
        st.userRefNo = d.data.user_ref_no;
        log('success', `user_ref_no resolved: ${st.userRefNo}`);
        _applyUserUI();
        _saveTab();
        return st.userRefNo;
      } else {
        log('warn', `user_ref_no fetch: ${d.detail || d.message}`);
        return null;
      }
    } catch (e) {
      log('warn', `user_ref_no fetch error: ${e.message}`);
      return null;
    }
  }

  /* ── API: create session ─────────────────────────────────────── */
  async function _createSession(rawPrompt, fileBase64, fileName) {
    const prov = st.provider;
    const mod  = effectiveModel();

    const body = {
      payload_identifier: {
        calling_app_name : st.appKey,
        group_code       : st.groupCode,
        appkey           : st.appKey,
        user_code        : st.userCode,
        user_timestamp   : ts(),
        client_ip        : st.clientIp,
        client_hostname  : '',
        client_browser   : st.clientBrowser,
      },
      payload_data: {
        mode           : 'BACKEND',
        raw_prompt     : rawPrompt,
        model_provider : prov,
        model_name     : mod,
        file_base64    : fileBase64 || null,
        file_name      : fileName   || null,
      },
    };

    log('info', `Creating session | provider=${prov} | model=${mod}`);
    const r = await fetch(`${API}/api/v1/session/create`, {
      method  : 'POST',
      headers : { 'Content-Type': 'application/json' },
      body    : JSON.stringify(body),
    });
    const d = await r.json();
    if (!d.success) throw new Error(d.detail || d.message || 'Session create failed');
    st.sessionId = d.data.session_id;
    log('success', `Session created: ${st.sessionId}`);
    _saveTab();
    return d.data;
  }

  /* ── API: process session (re-run with new prompt) ───────────── */
  async function _processSession(rawPrompt, fileBase64, fileName) {
    const prov = st.provider;
    const mod  = effectiveModel();

    const body = {
      raw_prompt     : rawPrompt,
      model_provider : prov,
      model_name     : mod,
      file_base64    : fileBase64 || null,
      file_name      : fileName   || null,
    };

    log('info', `Re-processing session ${st.sessionId} | provider=${prov} | model=${mod}`);
    const r = await fetch(`${API}/api/v1/session/${st.sessionId}/process`, {
      method  : 'POST',
      headers : { 'Content-Type': 'application/json' },
      body    : JSON.stringify(body),
    });
    const d = await r.json();
    if (!d.success) throw new Error(d.detail || d.message || 'Session process failed');
    log('success', `Session processed | in=${d.data.input_tokens} out=${d.data.output_tokens}`);
    return d.data;
  }

  /* ── API: standalone optimize ────────────────────────────────── */
  async function _callOptimize(prompt, file) {
    const form = new FormData();
    form.append('prompt', prompt);
    form.append('model', effectiveModel());
    if (file) form.append('file', file);

    log('info', `Optimize | model=${effectiveModel()}`);
    const r = await fetch(`${API}/api/v1/optimize/`, { method: 'POST', body: form });
    const d = await r.json();
    if (!d.success) throw new Error(d.detail || 'Optimization failed');
    log('success', `Optimized | in=${d.data.input_tokens} out=${d.data.output_tokens}`);
    return d.data.optimized_prompt;
  }

  /* ── File helpers ────────────────────────────────────────────── */
  let _attachedFile = null;

  async function _fileToB64(file) {
    return new Promise((res, rej) => {
      const r = new FileReader();
      r.onload  = () => res(r.result);
      r.onerror = rej;
      r.readAsDataURL(file);
    });
  }

  /* ── Core send flow ──────────────────────────────────────────── */
  async function _doSend(rawPrompt, forceNewSession) {
    if (!rawPrompt?.trim()) return;
    if (st.pending) return;
    st.pending = true;
    _setSendState(true);
    hideWelcome();

    let fileBase64 = null, fileName = null;
    if (_attachedFile) {
      log('debug', `Encoding file: ${_attachedFile.name}`);
      fileBase64 = await _fileToB64(_attachedFile);
      fileName   = _attachedFile.name;
    }

    const typingEl = addTyping();
    scrollBottom();

    try {
      // Ensure payload row exists (for user_ref_no resolution)
      await _ensurePayload();

      // Resolve user_ref_no if not yet known
      if (!st.userRefNo) await _fetchUserRefNo();

      // Call backend
      let result;
      if (!st.sessionId || forceNewSession) {
        result = await _createSession(rawPrompt, fileBase64, fileName);
      } else {
        result = await _processSession(rawPrompt, fileBase64, fileName);
      }

      removeTyping();

      const msgObj = {
        id              : uid(),
        rawPrompt       : rawPrompt,
        optimizedPrompt : result.optimized_prompt || rawPrompt,
        aiResponse      : result.ai_response || '',
        provider        : result.model_provider || st.provider,
        model           : result.model_name || effectiveModel(),
        tokens          : { in: result.input_tokens || 0, out: result.output_tokens || 0 },
        hasFile         : result.has_file_context || !!_attachedFile,
        fileName        : fileName,
        ts              : new Date().toISOString(),
      };

      log('success', `Response | provider=${msgObj.provider} model=${msgObj.model} in=${msgObj.tokens.in} out=${msgObj.tokens.out}`);

      st.messages.push(msgObj);
      _saveTab();
      _renderUserMsg(msgObj);
      _renderAIMsg(msgObj);
      _renderHistory();

      if (_attachedFile) removeFile();
      scrollBottom();

    } catch (e) {
      removeTyping();
      log('error', `Send: ${e.message}`);
      addSysLine(`⚠ ${e.message}`, 'err');
      scrollBottom();
    } finally {
      st.pending = false;
      _setSendState(false);
    }
  }

  function _setSendState(disabled) {
    const btn = document.getElementById('sendBtn');
    if (btn) btn.disabled = disabled;
  }

  /* ── Re-render existing messages (e.g. after loadTab) ───────── */
  function _reRenderMessages() {
    const container = document.getElementById('messages');
    if (!container) return;
    container.innerHTML = '';
    if (!st.messages.length) { showWelcome(); return; }
    hideWelcome();
    st.messages.forEach(m => {
      _renderUserMsg(m);
      _renderAIMsg(m);
    });
    scrollBottom();
  }

  /* ══════════════════════════════════════════════════════════════
     PUBLIC API
  ══════════════════════════════════════════════════════════════ */

  /* ── Init ─────────────────────────────────────────────────────── */
  function init() {
    _loadCfg();
    _loadTab();

    // version
    const wv = document.getElementById('wVer');
    if (wv) wv.textContent = `v${VER}`;

    // theme
    _applyTheme(st.theme);

    // log fab visibility
    if (st.logLevel !== 'none') document.getElementById('logFab')?.classList.remove('hidden');

    // provider UI
    _applyProviderUI();
    if (st.customModel) { const el = document.getElementById('modelOverride'); if (el) el.value = st.customModel; }

    // user UI
    _applyUserUI();

    // re-render stored messages (same tab, same sessionStorage)
    _reRenderMessages();
    _renderHistory();

    // health check
    _checkHealth();
    setInterval(_checkHealth, 30000);

    // auto-detect user_ref_no in background if not yet known
    if (!st.userRefNo) {
      setTimeout(async () => {
        await _ensurePayload();
        await _fetchUserRefNo();
      }, 800);
    }

    log('info', `LHSGPT v${VER} ready | API=${API || '(same origin)'}`);
    log('debug', `Tab session: ${st.sessionId || 'new'} | user: ${st.userCode}`);
  }

  /* ── Health check ────────────────────────────────────────────── */
  async function _checkHealth() {
    const dot = document.getElementById('connDot');
    const lbl = document.getElementById('connLabel');
    if (dot) { dot.className = 'conn-dot chk'; }
    if (lbl) lbl.textContent = 'Checking…';
    try {
      const r = await fetch(`${API}/api/v1/health`, { signal: AbortSignal.timeout(5000) });
      if (r.ok) {
        if (dot) dot.className = 'conn-dot on';
        if (lbl) lbl.textContent = 'Connected';
        log('debug', 'Health: OK');
      } else throw new Error(`HTTP ${r.status}`);
    } catch (e) {
      if (dot) dot.className = 'conn-dot off';
      if (lbl) lbl.textContent = 'Offline';
      log('warn', `Health: ${e.message}`);
    }
  }

  /* ── Theme toggle ────────────────────────────────────────────── */
  function toggleTheme() {
    st.theme = st.theme === 'dark' ? 'light' : 'dark';
    _applyTheme(st.theme);
    _saveCfg();
    log('debug', `Theme → ${st.theme}`);
  }

  /* ── Provider switch ─────────────────────────────────────────── */
  function switchProvider(el) {
    const prov = el.dataset.provider;
    const mod  = el.dataset.model;
    if (!prov) return;

    st.provider    = prov;
    st.model       = mod;
    st.customModel = '';
    const ov = document.getElementById('modelOverride');
    if (ov) ov.value = '';

    _applyProviderUI();
    _saveCfg();

    // Toast
    const toast = document.getElementById('providerToast');
    if (toast) {
      toast.classList.remove('hidden');
      toast.textContent = `Switched to ${cap(prov)}: ${mod}`;
      setTimeout(() => toast.classList.add('hidden'), 2400);
    }
    log('info', `Provider → ${prov}: ${mod}`);
  }

  /* ── Custom model override ───────────────────────────────────── */
  function onModelOverride() {
    st.customModel = (document.getElementById('modelOverride')?.value || '').trim();
    _applyProviderUI();
    _saveCfg();
    log('debug', `Custom model: "${st.customModel || '(none)'}"`);
  }

  /* ── New session (clears tab) ────────────────────────────────── */
  function newSession() {
    st.sessionId      = null;
    st.userRefNo      = null;
    st.payloadCreated = false;
    st.messages       = [];
    _saveTab();
    document.getElementById('messages').innerHTML = '';
    showWelcome();
    _renderHistory();
    document.getElementById('chatInput').value = '';
    autoResize(document.getElementById('chatInput'));
    removeFile();
    log('info', 'New session started');
    if (window.innerWidth <= 700) toggleSidebar();
  }

  /* ── File handling ───────────────────────────────────────────── */
  function onFileChange(input) {
    if (!input.files.length) return;
    _attachedFile = input.files[0];
    const pill = document.getElementById('filePill');
    const nm   = document.getElementById('fileName');
    if (pill) pill.classList.remove('hidden');
    if (nm)   nm.textContent = _attachedFile.name;
    log('info', `File: ${_attachedFile.name} (${(_attachedFile.size/1024).toFixed(1)} KB)`);
  }

  function removeFile() {
    _attachedFile = null;
    const fi = document.getElementById('fileInput');
    if (fi) fi.value = '';
    document.getElementById('filePill')?.classList.add('hidden');
  }

  /* ── Optimize button ─────────────────────────────────────────── */
  async function runOptimize() {
    const input  = document.getElementById('chatInput');
    const prompt = input?.value.trim();
    if (!prompt) { _flashInput(); return; }

    const btn = document.getElementById('optBtn');
    const lbl = document.getElementById('optBtnLabel');
    if (btn) { btn.classList.add('busy'); btn.disabled = true; }
    if (lbl) lbl.textContent = 'Optimizing…';
    log('info', `Standalone optimize | provider=${st.provider}`);

    try {
      const optimized = await _callOptimize(prompt, _attachedFile);
      if (input) { input.value = optimized; autoResize(input); }
      if (btn) { btn.style.color = 'var(--success)'; btn.style.borderColor = 'var(--success)'; }
      setTimeout(() => { if (btn) { btn.style.color = ''; btn.style.borderColor = ''; } }, 2200);
    } catch (e) {
      log('error', `Optimize: ${e.message}`);
      addSysLine(`⚠ Optimize: ${e.message}`, 'err');
    } finally {
      if (btn) { btn.classList.remove('busy'); btn.disabled = false; }
      if (lbl) lbl.textContent = 'Optimize';
    }
  }

  /* ── Send ────────────────────────────────────────────────────── */
  async function send() {
    const input  = document.getElementById('chatInput');
    const prompt = input?.value.trim();
    if (!prompt || st.pending) return;
    if (input) input.value = '';
    autoResize(input);
    await _doSend(prompt, false);
  }

  /* ── Chip click ──────────────────────────────────────────────── */
  function useChip(el) {
    const text  = el.textContent.replace(/^\S+\s/, '');
    const input = document.getElementById('chatInput');
    if (input) { input.value = text; autoResize(input); input.focus(); }
  }

  /* ── Keyboard ────────────────────────────────────────────────── */
  function onKey(e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  }

  /* ── Auto-resize textarea ────────────────────────────────────── */
  function autoResize(el) {
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 180) + 'px';
  }

  /* ── Sidebar ────────────────────────────────────────────────── */
  function toggleSidebar() {
    const sb = document.getElementById('sidebar');
    const ov = document.getElementById('mobOverlay');
    sb?.classList.toggle('open');
    const open = sb?.classList.contains('open');
    ov?.classList.toggle('show', open);
    ov?.classList.toggle('hidden', !open);
  }

  /* ── Settings modal ──────────────────────────────────────────── */
  function showSettings() {
    document.getElementById('s_userCode').value   = st.userCode;
    document.getElementById('s_clientIp').value   = st.clientIp;
    document.getElementById('s_browser').value    = st.clientBrowser;
    document.getElementById('s_appKey').value     = st.appKey;
    document.getElementById('s_groupCode').value  = st.groupCode;
    document.getElementById('s_logLevel').value   = st.logLevel;
    document.getElementById('settingsModal')?.classList.remove('hidden');
  }

  function hideSettings() {
    document.getElementById('settingsModal')?.classList.add('hidden');
  }

  function saveSettings() {
    st.userCode      = document.getElementById('s_userCode').value.trim()  || 'RO10';
    st.clientIp      = document.getElementById('s_clientIp').value.trim()  || '0.0.0.0';
    st.clientBrowser = document.getElementById('s_browser').value.trim()   || st.clientBrowser;
    st.appKey        = document.getElementById('s_appKey').value.trim()    || 'LHSGPT';
    st.groupCode     = document.getElementById('s_groupCode').value.trim() || 'LG';
    st.logLevel      = document.getElementById('s_logLevel').value;

    _saveCfg();
    _applyUserUI();
    hideSettings();

    // Reset resolved ref so it re-fetches with new user_code
    st.userRefNo      = null;
    st.payloadCreated = false;
    _saveTab();

    addSysLine('Settings saved ✓', 'ok');
    log('info', `Settings | user=${st.userCode} | logLevel=${st.logLevel}`);

    const fab = document.getElementById('logFab');
    if (st.logLevel !== 'none') fab?.classList.remove('hidden');
    else { fab?.classList.add('hidden'); document.getElementById('logConsole')?.classList.add('hidden'); }

    // Re-detect ref no with new user_code
    setTimeout(async () => {
      await _ensurePayload();
      await _fetchUserRefNo();
    }, 400);
  }

  /* ── Edit modal ─────────────────────────────────────────────── */
  function openEdit(msgId) {
    const msg = st.messages.find(m => m.id === msgId);
    if (!msg) return;
    st.editMsgId = msgId;
    document.getElementById('editOriginal').textContent  = msg.rawPrompt;
    document.getElementById('editPrompt').value          = msg.optimizedPrompt || msg.rawPrompt;
    document.getElementById('editProvider').value        = msg.provider || st.provider;
    document.getElementById('editModal')?.classList.remove('hidden');
    log('debug', `Edit modal opened for msg ${msgId}`);
  }

  function openEditFromAI(msgId) {
    // Same: open edit for the corresponding user message
    openEdit(msgId);
  }

  function closeEdit() {
    document.getElementById('editModal')?.classList.add('hidden');
    st.editMsgId = null;
  }

  async function resendEdit(withOptimize) {
    const prompt   = document.getElementById('editPrompt')?.value.trim();
    const provider = document.getElementById('editProvider')?.value;
    if (!prompt) return;

    // Temporarily switch provider if changed
    if (provider && provider !== st.provider) {
      const prov = document.getElementById(`prov-${provider}`);
      if (prov) switchProvider(prov);
    }

    closeEdit();

    if (withOptimize) {
      // Put in textarea and trigger optimize, then send
      const input = document.getElementById('chatInput');
      if (input) { input.value = prompt; autoResize(input); }
      const btn = document.getElementById('optBtn');
      const lbl = document.getElementById('optBtnLabel');
      if (btn) { btn.classList.add('busy'); btn.disabled = true; }
      if (lbl) lbl.textContent = 'Optimizing…';
      try {
        const optimized = await _callOptimize(prompt, _attachedFile);
        if (input) { input.value = optimized; autoResize(input); }
      } catch (e) {
        log('error', `Re-optimize: ${e.message}`);
      } finally {
        if (btn) { btn.classList.remove('busy'); btn.disabled = false; }
        if (lbl) lbl.textContent = 'Optimize';
      }
      // Send the (possibly optimized) content
      const finalPrompt = document.getElementById('chatInput')?.value.trim() || prompt;
      document.getElementById('chatInput').value = '';
      autoResize(document.getElementById('chatInput'));
      await _doSend(finalPrompt, false);
    } else {
      await _doSend(prompt, false);
    }
  }

  /* ── Diff modal ─────────────────────────────────────────────── */
  function openDiff(msgId) {
    const msg = st.messages.find(m => m.id === msgId);
    if (!msg) return;
    st.diffData = { original: msg.rawPrompt, optimized: msg.optimizedPrompt };
    document.getElementById('diffOriginal').textContent  = msg.rawPrompt;
    document.getElementById('diffOptimized').textContent = msg.optimizedPrompt;
    document.getElementById('diffModal')?.classList.remove('hidden');
  }

  function closeDiff() { document.getElementById('diffModal')?.classList.add('hidden'); }

  function useOptimized() {
    const input = document.getElementById('chatInput');
    if (input) { input.value = st.diffData.optimized; autoResize(input); input.focus(); }
    closeDiff();
  }

  /* ── Copy ────────────────────────────────────────────────────── */
  async function copyMsg(msgId) {
    const msg = st.messages.find(m => m.id === msgId);
    if (!msg) return;
    try {
      await navigator.clipboard.writeText(msg.aiResponse);
      addSysLine('Copied to clipboard ✓', 'ok');
      log('debug', 'AI response copied');
    } catch (e) {
      log('warn', 'Copy failed: ' + e.message);
    }
  }

  /* ── Scroll to message ───────────────────────────────────────── */
  function scrollToMsg(msgId) {
    const el = document.getElementById(`msg-u-${msgId}`);
    if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'start' }); if (window.innerWidth <= 700) toggleSidebar(); }
  }

  /* ── Log console ─────────────────────────────────────────────── */
  function toggleLog() {
    const c   = document.getElementById('logConsole');
    const fab = document.getElementById('logFab');
    if (c?.classList.contains('hidden')) {
      c.classList.remove('hidden'); fab?.classList.add('hidden');
    } else {
      c?.classList.add('hidden');
      if (st.logLevel !== 'none') fab?.classList.remove('hidden');
    }
  }

  function clearLogs() { const b = document.getElementById('logBody'); if (b) b.innerHTML = ''; }

  /* ── Modal bg close ──────────────────────────────────────────── */
  function closeModalOnBg(event, id) {
    if (event.target.id === id) document.getElementById(id)?.classList.add('hidden');
  }

  /* ── Flash input border ──────────────────────────────────────── */
  function _flashInput() {
    const row = document.getElementById('inputRow');
    if (!row) return;
    row.style.borderColor = 'var(--error)';
    setTimeout(() => row.style.borderColor = '', 900);
  }

  /* Return public interface */
  return {
    init,
    toggleTheme,
    switchProvider,
    onModelOverride,
    newSession,
    onFileChange,
    removeFile,
    runOptimize,
    send,
    useChip,
    onKey,
    autoResize,
    toggleSidebar,
    showSettings,
    hideSettings,
    saveSettings,
    openEdit,
    openEditFromAI,
    closeEdit,
    resendEdit,
    openDiff,
    closeDiff,
    useOptimized,
    copyMsg,
    scrollToMsg,
    toggleLog,
    clearLogs,
    closeModalOnBg,
    log,    // expose for debugging from console
  };

})();

/* ── Bootstrap ───────────────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', App.init);