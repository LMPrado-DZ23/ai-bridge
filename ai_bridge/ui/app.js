/* AI Bridge – app.js */
'use strict';

// ── Icons ─────────────────────────────────────────────────────────────────────

const ICONS = {
  claude_code:    `<img src="assets/icons/claude-mark.png" class="ab-brand-mark ab-brand-mark--claude" alt="Claude Code">`,
  claude_desktop: `<img src="assets/icons/claude-mark.png" class="ab-brand-mark ab-brand-mark--claude" alt="Claude Desktop">`,
  codex:          `<img src="assets/icons/codex-mark.png" class="ab-brand-mark ab-brand-mark--codex" alt="Codex">`,
  bridge:         `<img src="assets/icons/bridge-mark.svg" class="ab-brand-mark ab-brand-mark--bridge" alt="AI Bridge">`,
};

const PROVIDER_LOGOS = {
  anthropic: 'anthropic.svg', claude: 'anthropic.svg',
  'claude code': 'anthropic.svg', 'claude desktop': 'anthropic.svg',
  google: 'google.svg', gemini: 'googlegemini.svg',
  'google gemini': 'googlegemini.svg', 'google gemini (api key)': 'googlegemini.svg',
  openrouter: 'openrouter.svg', deepseek: 'deepseek.svg',
  openai: 'openai.svg', codex: 'openai.svg',
  mistral: 'mistralai.svg', mistralai: 'mistralai.svg', groq: 'groq.svg',
  together: 'togetherai.svg', 'together ai': 'togetherai.svg',
  ollama: 'ollama.svg', xai: 'x.svg', qwen: 'qwen.svg',
  'github copilot': 'githubcopilot.svg', copilot: 'githubcopilot.svg',
};

function providerLogo(name) {
  const file = PROVIDER_LOGOS[String(name || '').trim().toLowerCase()];
  const initial = escHtml((name || '?').trim().charAt(0).toUpperCase());
  return file
    ? `<img class="ab-provider-logo" src="assets/brands/providers/${file}" alt="" aria-hidden="true" onerror="this.hidden=true;this.nextElementSibling.hidden=false"><span class="ab-provider-logo__fallback" hidden>${initial}</span>`
    : `<span class="ab-provider-logo__fallback">${initial}</span>`;
}

// ── State ─────────────────────────────────────────────────────────────────────

let _state = { ok: false, providers: [], targets: [], proxy_running: false, port: null };
let _currentScreen = 'home';
let _currentTarget = null;
let _refreshTimer = null;
let _editingProvider = null;
let _providerTests = Object.create(null);

// ── Pywebview bridge ───────────────────────────────────────────────────────────
//
// Em modo navegador (pywebview indisponível) o servidor local injeta
// `window.__BRIDGE_TOKEN__` e a mesma API é chamada por HTTP. O contrato é
// idêntico: mesmo nome de método, mesmos argumentos, mesmo retorno.

function _httpApi() {
  const token = window.__BRIDGE_TOKEN__;
  if (!token) return null;
  return new Proxy({}, {
    get: (_target, method) => async (...args) => {
      try {
        const response = await fetch(`/api/${String(method)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Bridge-Token': token },
          body: JSON.stringify({ args }),
        });
        if (!response.ok) {
          const detail = await response.json().catch(() => ({}));
          console.error('api error', method, response.status, detail.error || '');
          return { ok: false, error: detail.error || `HTTP ${response.status}` };
        }
        return await response.json();
      } catch (e) {
        console.error('api error', method, e);
        return { ok: false, error: String(e) };
      }
    },
  });
}

if (!(window.pywebview && window.pywebview.api) && window.__BRIDGE_TOKEN__) {
  window.pywebview = { api: _httpApi() };
  // Marca o modo navegador: não existe `pywebviewready` aqui, então o boot
  // precisa acontecer pelo caminho de fallback.
  window.__BRIDGE_BROWSER__ = true;
}

async function api(method, ...args) {
  try {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api[method] === 'function') {
      return await window.pywebview.api[method](...args);
    }
  } catch (e) {
    console.error('api error', method, e);
  }
  return null;
}

// ── Toast ─────────────────────────────────────────────────────────────────────

function toast(msg, type = 'info') {
  const container = document.getElementById('ab-toasts');
  if (!container) return;
  const el = document.createElement('div');
  el.className = `ab-toast ab-toast--${type}`;
  el.textContent = msg;
  container.appendChild(el);
  requestAnimationFrame(() => el.classList.add('ab-toast--visible'));
  setTimeout(() => {
    el.classList.remove('ab-toast--visible');
    setTimeout(() => el.remove(), 300);
  }, 3000);
}

// ── Navigation ────────────────────────────────────────────────────────────────

function go(screen, extra) {
  if (_bootInFlight) _navDuringBoot = true;
  document.querySelectorAll('.ab-screen').forEach(s => s.hidden = true);
  const el = document.querySelector(`[data-screen="${screen}"]`);
  if (!el) return;
  el.hidden = false;
  _currentScreen = screen;
  if (screen !== 'jobs') stopJobsRefresh();   // sair de Tarefas encerra o auto-refresh

  if (screen === 'home') renderHome();
  else if (screen === 'target') { _currentTarget = extra; renderTarget(extra); }
  else if (screen === 'providers') renderProviders();
  else if (screen === 'add') { _editingProvider = extra || null; renderAdd(extra); }
  else if (screen === 'settings') { renderSettings(); renderAuthCard(); }
  else if (screen === 'monitor') renderMonitor();
  else if (screen === 'logs') renderLogs();
  else if (screen === 'agents') renderAgents();
  else if (screen === 'jobs') { renderJobs(); renderResultsCard(); }
  else if (screen === 'reviews') renderReviews();
  else if (screen === 'workflows') renderWorkflows();
  else if (screen === 'mcp') renderMcp();
  renderSidebar();
}

// ── Sidebar (menu persistente) ───────────────────────────────────────────────

function renderSidebar() {
  const providers = _state.providers || [];
  const targets = _state.targets || [];

  const targetsEl = document.getElementById('sidebar-targets');
  if (targetsEl) {
    targetsEl.innerHTML = targets.map(t => {
      const state = t.connected ? 'on' : t.installed ? 'idle' : 'off';
      const active = _currentScreen === 'target' && _currentTarget === t.id;
      const hint = t.connected ? 'conectado' : t.installed ? 'instalado' : '—';
      // Destino ausente não abre tela de configuração: não há o que configurar.
      const abrir = t.installed || t.connected;
      return `<button type="button" class="ab-navitem${active ? ' is-active' : ''}"
        ${abrir ? '' : 'disabled aria-disabled="true" title="Não instalado nesta máquina"'}
        data-nav-target="${escHtml(t.id)}">
        <span class="ab-navdot ab-navdot--${state}"></span>
        <span class="ab-navitem__name">${escHtml(t.name)}</span>
        <span class="ab-navitem__hint">${hint}</span>
      </button>`;
    }).join('');
    targetsEl.querySelectorAll('[data-nav-target]').forEach(btn => {
      if (btn.disabled) return;
      btn.addEventListener('click', () => go('target', btn.dataset.navTarget));
    });
  }

  const providersEl = document.getElementById('sidebar-providers');
  if (providersEl) {
    providersEl.innerHTML = providers.map(p => {
      const auth = p.auth || { kind: 'api_key' };
      const dot = auth.kind === 'oauth' ? (auth.connected ? 'on' : 'idle') : 'oauth';
      const active = _currentScreen === 'add' && _editingProvider === p.name;
      return `<button type="button" class="ab-navitem${active ? ' is-active' : ''}" data-nav-provider="${escHtml(p.name)}">
        <span class="ab-navdot ab-navdot--${dot}"></span>
        <span class="ab-navitem__name">${escHtml(p.name)}</span>
        <span class="ab-navitem__hint">${(p.models || []).length}</span>
      </button>`;
    }).join('') || '<div class="ab-hint" style="padding:4px 8px">Nenhum provedor ainda.</div>';
    providersEl.querySelectorAll('[data-nav-provider]').forEach(btn => {
      btn.addEventListener('click', () => go('add', btn.dataset.navProvider));
    });
  }

  const settingsBtn = document.getElementById('btn-settings');
  if (settingsBtn) settingsBtn.classList.toggle('is-active', _currentScreen === 'settings');
  const monitorBtn = document.getElementById('btn-monitor');
  if (monitorBtn) monitorBtn.classList.toggle('is-active', _currentScreen === 'monitor');
  const logsBtn = document.getElementById('btn-logs');
  if (logsBtn) logsBtn.classList.toggle('is-active', _currentScreen === 'logs');
  const jobsBtn = document.getElementById('btn-jobs');
  if (jobsBtn) {
    jobsBtn.classList.toggle('is-active', _currentScreen === 'jobs');
    if (_currentScreen === 'jobs') jobsBtn.setAttribute('aria-current', 'page');
    else jobsBtn.removeAttribute('aria-current');
  }
  const mcpBtn = document.getElementById('btn-mcp');
  if (mcpBtn) {
    mcpBtn.classList.toggle('is-active', _currentScreen === 'mcp');
    if (_currentScreen === 'mcp') mcpBtn.setAttribute('aria-current', 'page');
    else mcpBtn.removeAttribute('aria-current');
  }
  const workflowsBtn = document.getElementById('btn-workflows');
  if (workflowsBtn) {
    workflowsBtn.classList.toggle('is-active', _currentScreen === 'workflows');
    if (_currentScreen === 'workflows') workflowsBtn.setAttribute('aria-current', 'page');
    else workflowsBtn.removeAttribute('aria-current');
  }
  const reviewsBtn = document.getElementById('btn-reviews');
  if (reviewsBtn) {
    reviewsBtn.classList.toggle('is-active', _currentScreen === 'reviews');
    if (_currentScreen === 'reviews') reviewsBtn.setAttribute('aria-current', 'page');
    else reviewsBtn.removeAttribute('aria-current');
  }
  const agentsBtn = document.getElementById('btn-agents');
  if (agentsBtn) {
    agentsBtn.classList.toggle('is-active', _currentScreen === 'agents');
    if (_currentScreen === 'agents') agentsBtn.setAttribute('aria-current', 'page');
    else agentsBtn.removeAttribute('aria-current');
  }

  // Consistência de acessibilidade: todo item ativo anuncia a página atual.
  // Antes só alguns itens recebiam aria-current; em Configurações, Monitoramento e
  // Logs o leitor de tela não sabia onde estava (medido: aria-current = 0).
  document.querySelectorAll('.ab-navitem').forEach(btn => {
    if (btn.classList.contains('is-active')) btn.setAttribute('aria-current', 'page');
    else btn.removeAttribute('aria-current');
  });

  const countEl = document.getElementById('home-provider-count');
  if (countEl) countEl.textContent = providers.length;

  const statusEl = document.getElementById('sidebar-status');
  if (statusEl) {
    const running = _state.proxy_running;
    statusEl.textContent = running === false
      ? 'proxy parado'
      : `proxy ativo · porta ${_state.port || '—'}`;
    statusEl.classList.toggle('ab-status--off', running === false);
  }
}

// ── Render: Home ──────────────────────────────────────────────────────────────

async function renderSessionCard() {
  const card = document.getElementById('session-card');
  const box = document.getElementById('session-options');
  const status = document.getElementById('session-status');
  if (!card || !box) return;
  const provCount = _state.providers ? _state.providers.length : 0;

  const res = await api('detected_sessions');
  const sessions = (res && res.sessions) || [];
  const semModelos = (_state.providers || []).filter(p => !(p.models || []).length);
  // O card fica enquanto faltar modelo: provedor sem modelo não atende e o
  // usuário precisa da orientação na tela, não de um toast que some.
  if ((provCount > 0 && semModelos.length === 0) || sessions.length === 0 && semModelos.length === 0) {
    card.hidden = true;
    return;
  }
  card.hidden = false;
  if (status && semModelos.length) {
    status.textContent = `${semModelos.map(p => p.name).join(', ')} sem modelos: ` +
      'abra Provedores > Editar e informe a lista, ou use Atualizar modelos.';
  }
  box.innerHTML = sessions.map(item => `
    <button type="button" class="ab-btn ab-btn--primary ab-btn--sm" data-session="${escHtml(item.source)}">
      Usar ${escHtml(item.label)}
    </button>`).join(' ');
  box.querySelectorAll('[data-session]').forEach(btn => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      const created = await api('create_provider_from_session', btn.dataset.session);
      if (created && created.ok) {
        const semModelos = !created.models;
        const dica = (created.discovery && created.discovery.hint) || '';
        toast(semModelos
          ? `Provedor ${created.name} criado, mas ainda sem modelos.`
          : `Provedor ${created.name} criado com ${created.models} modelo(s).`,
          semModelos ? 'info' : 'success');
        // Sem modelo o provedor não atende: dizer o que fazer, não só "criado".
        if (status) {
          status.textContent = semModelos
            ? `${created.label}: ${created.base_url} — sem modelos. ${dica}`
            : `${created.label}: ${created.base_url}`;
        }
        await refresh();
        await renderHome();
      } else {
        const msg = (created && (created.error || created.reason)) || 'Não foi possível criar o provedor.';
        toast(msg, 'error');
        if (status) status.textContent = msg;
        btn.disabled = false;
      }
    });
  });
  if (status && !status.textContent) {
    status.textContent = 'Nada é enviado a lugar nenhum até você usar um provedor.';
  }
}

function renderHome() {
  renderSessionCard();
  const warning = document.getElementById('port-warning');
  const warningMsg = document.getElementById('port-warning-msg');
  if (warning) {
    const fallback = !!_state.port_fallback;
    warning.hidden = !fallback;
    if (fallback && warningMsg) {
      warningMsg.textContent =
        `O proxy está em ${_state.port} porque a porta ${_state.configured_port} ` +
        'está ocupada. Aponte o cliente para a porta exibida ou libere a original.';
    }
  }

  const provCount = _state.providers ? _state.providers.length : 0;
  const badge = document.getElementById('home-provider-count');
  if (badge) badge.textContent = provCount > 0 ? provCount : '';

  const container = document.getElementById('target-cards');
  if (!container) return;

  // Só entra na home o destino que existe nesta máquina (ou já conectado).
  const allTargets = _state.targets || [];
  const targets = allTargets.filter(t => t.installed || t.connected);
  const missingTargets = allTargets.length - targets.length;
  if (targets.length === 0) {
    container.innerHTML = '<div class="ab-empty">Carregando alvos…</div>';
    return;
  }

  container.innerHTML = targets.map(t => {
    let dotClass = 'ab-target-card__dot';
    let statusLabel = '';
    if (t.connected && t.id === 'claude_desktop') { dotClass += ' ab-target-card__dot--available'; statusLabel = 'Conectado via AI Bridge'; }
    else if (t.connected) { dotClass += ' ab-target-card__dot--connected'; statusLabel = 'Conectado'; }
    else if (t.installed) { dotClass += ' ab-target-card__dot--available'; statusLabel = 'Instalado'; }
    else { dotClass += ' ab-target-card__dot--unavailable'; statusLabel = 'Não instalado'; }
    // Destino não instalado não promete integração: sem ação, e com o motivo no title.
    const clickable = t.installed || t.connected;

    const icon = ICONS[t.id] || ICONS.bridge;

    return `<button class="ab-target-card" data-target="${escHtml(t.id)}"
      ${clickable ? '' : 'disabled aria-disabled="true" title="Não instalado nesta máquina"'}
      ${clickable ? '' : 'style="opacity:.55;cursor:not-allowed"'}>
      <div class="ab-target-card__icon">${icon}</div>
      <div class="ab-target-card__body">
        <div class="ab-target-card__name">${t.name}</div>
        <div class="ab-target-card__desc">${t.desc || ''}</div>
      </div>
      <div class="ab-target-card__status">
        <span class="${dotClass}"></span>
        <span class="ab-target-card__status-label">${statusLabel}</span>
      </div>
    </button>`;
  }).join('');

  container.querySelectorAll('.ab-target-card').forEach(card => {
    if (card.disabled) return;
    card.addEventListener('click', () => go('target', card.dataset.target));
  });

  const missingNote = document.getElementById('targets-missing');
  if (missingNote) {
    missingNote.textContent = missingTargets
      ? `${missingTargets} destino(s) não instalado(s) nesta máquina ficam fora da lista.`
      : '';
  }

  const stats = document.getElementById('home-stats');
  if (stats) {
    const models = (_state.models || []).length;
    stats.innerHTML =
      `<div class="ab-stat"><span>${provCount}</span><small>provedores</small></div>` +
      `<div class="ab-stat"><span>${models}</span><small>modelos</small></div>` +
      `<div class="ab-stat"><span>${_state.proxy_running === false ? 'off' : 'ativo'}</span><small>proxy</small></div>`;
  }
  renderSidebar();
}

// ── Render: Target detail ─────────────────────────────────────────────────────

function renderTarget(key) {
  const targets = _state.targets || [];
  const t = targets.find(x => x.id === key);
  if (!t) { go('home'); return; }

  const hasProvider = _state.providers && _state.providers.length > 0;

  // Icons
  const iconLeft = document.getElementById('target-icon-left');
  const iconRight = document.getElementById('target-icon-right');
  if (iconLeft) iconLeft.innerHTML = ICONS[t.id] || ICONS.bridge;
  if (iconRight) iconRight.innerHTML = ICONS.bridge;

  // Title / desc
  const titleEl = document.getElementById('target-title');
  const descEl = document.getElementById('target-desc');
  if (titleEl) titleEl.textContent = t.name;
  if (descEl) descEl.textContent = t.desc || '';

  // Connection line
  const connLine = document.getElementById('target-conn-line');
  if (connLine) {
    connLine.classList.toggle('ab-conn-bridge--active', t.mode === 'bridge' || (t.mode == null && t.connected));
  }

  // Status
  const statusEl = document.getElementById('target-conn-status');
  if (statusEl) {
    if (!t.installed) statusEl.textContent = 'Não instalado neste sistema';
    else if (t.id === 'claude_desktop' && t.mode === 'bridge') {
      const available = (_state.models || []).slice(0, 3).map(m => m.label).join(' · ');
      statusEl.textContent = available
        ? 'AI Bridge configurado · modelos disponíveis: ' + available
        : 'AI Bridge configurado, mas nenhum modelo está disponível.';
    }
    else if (t.id === 'claude_desktop' && t.mode === 'external') statusEl.textContent = 'Outro gateway está ativo. Escolha AI Bridge ou Provedor padrão.';
    else if (t.connected && t.id === 'codex') statusEl.textContent = 'Conectado via AI Bridge · modelo padrão: ' + (_state.active_model_label || 'não selecionado');
    else if (t.connected) statusEl.textContent = 'Conectado via AI Bridge';
    else statusEl.textContent = 'Usando provedor original';
  }

  // Pill toggle
  const pillBridge = document.getElementById('pill-bridge');
  const pillOriginal = document.getElementById('pill-original');
  if (pillBridge && pillOriginal) {
    const bridgeActive = t.mode ? t.mode === 'bridge' : !!t.connected;
    const originalActive = t.mode ? t.mode === 'original' : !t.connected;
    pillBridge.classList.toggle('ab-pill-btn--active', bridgeActive);
    pillOriginal.classList.toggle('ab-pill-btn--active', originalActive);
  }

  // Codex default model selection. This changes only the default model, not login/auth.
  const modelWrap = document.getElementById('target-model-select-wrap');
  const modelSelect = document.getElementById('target-model-select');
  const modelLabel = document.getElementById('target-model-label');
  if (modelWrap) modelWrap.hidden = t.id !== 'codex';
  if (modelLabel) modelLabel.textContent = t.id === 'codex'
    ? 'Modelo padrão para novas sessões do Codex'
    : 'Modelo padrão para novas sessões';
  if (modelSelect && t.id === 'codex') {
    const models = _state.models || [];
    modelSelect.innerHTML = models.length
      ? models.map(m => '<option value="' + escHtml(m.value) + '">' + escHtml(m.label) + '</option>').join('')
      : '<option value="">Nenhum modelo configurado</option>';
    modelSelect.value = _state.active_model || (models[0]?.value || '');
    modelSelect.disabled = models.length === 0;
  }

  // No provider warning
  const noProv = document.getElementById('target-no-provider');
  if (noProv) noProv.hidden = hasProvider;
}

// ── Render: Providers list ────────────────────────────────────────────────────

async function renderProviders() {
  const container = document.getElementById('provider-list-screen');
  if (!container) return;
  const catalogHint = document.getElementById('provider-catalog-hint');
  const catalog = await api('get_catalog');
  if (catalogHint && catalog?.ok) {
    const entries = catalog.catalog || [];
    const modelCount = entries.reduce((n, e) => n + String(e.models || '').split(/\r?\n/).filter(Boolean).length, 0);
    catalogHint.textContent = `Catálogo disponível: ${entries.length} provedores e ${modelCount} modelos sugeridos. Modelos reais dependem do endpoint e podem ser importados pelo botão Testar conexão.`;
  }
  // Diagnóstico local: credencial, validade e URL do request por provedor.
  const diag = await api('provider_diagnostics');
  const info = {};
  for (const row of (diag && diag.providers) || []) info[row.name] = row;

  const providers = _state.providers || [];
  if (providers.length === 0) {
    container.innerHTML = '<div class="ab-empty">Nenhum provedor configurado.<br><button class="ab-btn ab-btn--primary ab-btn--sm" data-open-add>Adicionar provedor</button></div>';
    container.querySelector('[data-open-add]')?.addEventListener('click', () => go('add'));
    return;
  }

  container.innerHTML = providers.map(p => {
    const modelCount = (p.models || []).length;
    const auth = p.auth || { kind: 'api_key' };
    const d = info[p.name] || null;
    const isOauth = auth.kind === 'oauth';
    const isCookie = auth.kind === 'cookie';
    const badge = isOauth
      ? `<span class="ab-badge ab-badge--oauth">OAuth · ${escHtml(auth.source || '')}${auth.connected ? ' ✓' : ''}</span>`
      : isCookie
        ? '<span class="ab-badge ab-badge--cookie">Cookie</span>'
        : '<span class="ab-badge ab-badge--api">API key</span>';
    const session = (isOauth && !auth.connected)
      ? '<span class="ab-badge ab-badge--off">sem sessão</span>' : '';
    const test = _providerTests[p.name] || (p.last_test && {
      ok: p.last_test.ok,
      verification: p.last_test.verification,
      models_count: p.last_test.models_count,
      message: p.last_test.message,
      error: p.last_test.ok ? '' : p.last_test.message,
      tested_at: p.last_test.tested_at,
    });
    const status = test?.ok && test.verification === 'oauth_session'
      ? `<span class="ab-provider-status ab-provider-status--ok">${escHtml(test.message || 'Sessão OAuth válida')}</span>`
      : test?.ok
      ? `<span class="ab-provider-status ab-provider-status--ok">API testada · ${test.models_count ?? modelCount} modelo(s) retornado(s)</span>`
      : test
        ? `<span class="ab-provider-status ab-provider-status--error">Teste falhou · ${escHtml(test.error || 'erro não informado')}</span>`
      : '<span class="ab-provider-status ab-provider-status--unknown">Não testada</span>';
    const testedAt = test?.tested_at
      ? `<span class="ab-hint">último teste: ${escHtml(test.tested_at)}</span>` : '';
    const meta = [p.base_url || '', `${modelCount} modelo${modelCount === 1 ? '' : 's'} cadastrado${modelCount === 1 ? '' : 's'}`]
      .filter(Boolean).join(' · ');
    const modelList = Array.from(new Set((p.models || []).map(m => m.label || m.id || m).filter(Boolean)));
    const loginBtn = (isOauth && !auth.connected)
      ? `<button class="ab-btn ab-btn--ghost ab-btn--sm" data-login="${escHtml(p.name)}">Entrar</button>` : '';
    const reauthBtn = (isOauth && auth.connected)
      ? `<button class="ab-btn ab-btn--ghost ab-btn--sm" data-reauth="${escHtml(p.name)}">Reautenticar</button>` : '';
    // Diagnostico local: credencial, validade e URL do request.
    const diagParts = [];
    if (d) {
      diagParts.push(`credencial: ${d.credential}`);
      if (d.expires_at) diagParts.push(`expira ${d.expires_at}`);
      if (d.request_url) diagParts.push(`POST ${d.request_url}`);
    }
    const diagLine = diagParts.length
      ? `<div class="ab-provider-item__diag ab-hint">${escHtml(diagParts.join(' · '))}</div>` : '';

    return `<div class="ab-provider-item">
      <div class="ab-provider-item__icon">${providerLogo(p.name)}</div>
      <div class="ab-provider-item__info">
        <div class="ab-provider-item__name">${escHtml(p.name)} ${badge} ${session}</div>
        <div class="ab-provider-item__sub">${escHtml(meta)}</div>
        <div class="ab-provider-item__status">${status} ${testedAt}</div>
        <div class="ab-provider-models" title="Modelos cadastrados">${modelList.length ? modelList.map(m => `<span>${escHtml(m)}</span>`).join('') : '<span>nenhum modelo cadastrado — use Editar → Testar conexão → importar</span>'}</div>
        ${diagLine}
      </div>
      <div class="ab-provider-item__actions">
        ${loginBtn}
        ${reauthBtn}
        <button class="ab-btn ab-btn--ghost ab-btn--sm" data-test-provider="${escHtml(p.name)}">Testar API</button>
        <button class="ab-btn ab-btn--ghost ab-btn--sm" data-edit="${escHtml(p.name)}">Editar</button>
        <button class="ab-btn ab-btn--ghost ab-btn--sm ab-btn-danger" data-remove="${escHtml(p.name)}">Remover</button>
      </div>
    </div>`;
  }).join('');

  container.querySelectorAll('[data-test-provider]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const name = btn.dataset.testProvider;
      btn.disabled = true; btn.textContent = 'Testando…';
      const result = await api('test_provider', '', '', name);
      _providerTests[name] = result || { ok: false, error: 'O servidor local não respondeu.' };
      await api('record_provider_test', name, _providerTests[name]);
      btn.disabled = false; btn.textContent = 'Testar API';
      await renderProviders();
    });
  });

  container.querySelectorAll('[data-login]').forEach(btn => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      const res = await api('get_oauth_login_url', btn.dataset.login);
      btn.disabled = false;
      if (res && res.ok) {
        toast('Login aberto no navegador. Conclua e volte ao AI Bridge.', 'success');
        pollOauth(btn.dataset.login);
      } else toast(res?.error || 'Não foi possível iniciar o login.', 'error');
    });
  });

  container.querySelectorAll('[data-reauth]').forEach(btn => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      const res = await api('reauth_oauth', btn.dataset.reauth);
      btn.disabled = false;
      if (res && res.ok && res.renewed) toast('Sessão renovada.', 'success');
      else if (res && res.ok && res.url) toast('Sessão expirada — login aberto no navegador.', 'info');
      else toast(res?.error || 'Falha ao reautenticar.', 'error');
      await refresh();
      renderProviders();
    });
  });

  container.querySelectorAll('[data-edit]').forEach(btn => {
    btn.addEventListener('click', () => go('add', btn.dataset.edit));
  });
  container.querySelectorAll('[data-remove]').forEach(btn => {
    btn.addEventListener('click', () => {
      const name = btn.dataset.remove;
      const item = btn.closest('.ab-provider-item');
      if (!item) return;
      const existing = item.querySelector('.ab-confirm');
      if (existing) { existing.remove(); return; }
      const confirm = document.createElement('div');
      confirm.className = 'ab-confirm';
      confirm.innerHTML = `<span class="ab-confirm__msg">Remover "${escHtml(name)}"?</span>
        <button class="ab-confirm__yes btn btn-ghost btn-sm ab-btn-danger" type="button">Remover</button>
        <button class="ab-confirm__no btn btn-ghost btn-sm" type="button">Cancelar</button>`;
      item.appendChild(confirm);
      confirm.querySelector('.ab-confirm__no').addEventListener('click', () => confirm.remove());
      confirm.querySelector('.ab-confirm__yes').addEventListener('click', async () => {
        confirm.remove();
        const res = await api('remove_provider', name);
        if (res && res.ok) {
          toast(`Provedor "${name}" removido.`);
          await refresh();
          renderProviders();
        } else {
          toast(res?.error || 'Erro ao remover.', 'error');
        }
      });
    });
  });
}

// ── Render: Agentes (descoberta read-only) ───────────────────────────────────

const AGENT_STATE_BADGE = {
  discovered: '<span class="ab-badge ab-badge--ok">instalado</span>',
  wrapper_rejected: '<span class="ab-badge ab-badge--off">wrapper bloqueado</span>',
  unsupported_platform: '<span class="ab-badge ab-badge--off">plataforma não suportada</span>',
  unavailable: '<span class="ab-badge ab-badge--off">indisponível</span>',
  not_found: '<span class="ab-badge ab-badge--off">não instalado</span>',
};

function agentVersionLabel(agent) {
  if (agent.version_status === 'ok') return escHtml(agent.version || 'versão não informada');
  if (agent.version_status === 'timeout') return 'versão: sem resposta';
  if (agent.version_status === 'error') return 'versão: erro ao executar';
  if (agent.version_status === 'unexpected') return 'versão: resposta não reconhecida';
  return 'versão não lida';
}

function agentClaims(agent) {
  // As quatro dimensões nunca são colapsadas num único rótulo.
  const auth = (agent.auth && agent.auth.status) || 'unknown';
  const connected = agent.connected || 'not_applicable';
  const tested = agent.tested || 'not_run';
  const testedLabel = tested === 'not_run' ? 'não testado' : tested;
  return `autenticação: ${auth === 'unknown' ? 'desconhecida' : auth} · conectado: ${connected === 'not_applicable' ? 'n/a' : connected} · ${testedLabel}`;
}


// Execução: o texto da tela segue a política real, não uma constante de versão.
let _policyCache = null;

async function executionPolicy() {
  if (_policyCache && (Date.now() - _policyCache.at) < 15000) return _policyCache.value;
  const res = await api('execution_policy_status');
  _policyCache = { at: Date.now(), value: res || { ok: false, enabled: false } };
  return _policyCache.value;
}

function describePolicy(policy) {
  if (!policy || !policy.enabled) {
    return 'Execução desligada: crie uma política (aba Tarefas) para liberar agentes, '
      + 'diretórios e limites. Sem ela nada roda.';
  }
  const agentes = (policy.agents || []).join(', ') || '—';
  const raizes = (policy.workspace_roots || []).length;
  const até = policy.expires_at ? `válida até ${policy.expires_at}` : 'sem prazo';
  return `Execução liberada pela política (${até}) · agentes: ${agentes} · `
    + `${raizes} diretório(s) permitido(s) · teto de ${policy.max_timeout_seconds || '—'}s`;
}

async function applyExecutionPolicy() {
  const policy = await executionPolicy();
  const texto = describePolicy(policy);
  const agentsNote = document.getElementById('agents-exec-note');
  if (agentsNote) agentsNote.textContent = texto;
  const jobsNote = document.getElementById('jobs-exec-note');
  if (jobsNote) {
    jobsNote.textContent = 'Fila persistente de execuções. A saída não é guardada. ' + texto;
  }
  const titulo = document.getElementById('policy-title');
  if (titulo) {
    titulo.textContent = policy && policy.enabled ? 'Política ativa' : 'Habilitar execução';
  }
  const desc = document.getElementById('policy-desc');
  if (desc) {
    desc.textContent = policy && policy.enabled
      ? 'Já existe política válida. O formulário abaixo cria uma nova e substitui a atual.'
      : 'Executar exige uma política criada por você: quais agentes, quais diretórios, '
        + 'qual teto e até quando vale. Sem ela nada roda.';
  }
  const gate = document.getElementById('run-gate');
  if (gate) {
    gate.textContent = policy && policy.enabled
      ? texto
      : 'A execução está desligada: a prévia mostra exatamente o que rodaria.';
  }
  return policy;
}

// Instalação facilitada: mostra o comando oficial e só executa após confirmação.
// O texto vem do catálogo (não do usuário) e passa por escHtml antes do innerHTML.
function agentInstallBlock(agent) {
  const info = agent.install || {};
  const id = escHtml(agent.id);
  const url = info.url ? `<a class="ab-link" href="${escHtml(info.url)}" target="_blank" rel="noopener">documentação</a>` : '';
  if (info.kind === 'none' || !info.kind) {
    return `<div class="ab-agent-install" data-install-box="${id}">
      <span class="ab-hint">sem comando oficial${url ? ' · ' + url : ''}</span>
    </div>`;
  }
  if (info.kind === 'remote_script') {
    return `<div class="ab-agent-install" data-install-box="${id}">
      <code class="ab-code">${escHtml(info.script || '')}</code>
      <span class="ab-hint">script remoto: copie e rode no seu terminal${url ? ' · ' + url : ''}</span>
      <button class="ab-btn ab-btn--ghost ab-btn--sm" type="button"
              data-copy="${id}">Copiar comando</button>
    </div>`;
  }
  if (info.kind !== 'executable') {
    return `<div class="ab-agent-install" data-install-box="${id}">
      <span class="ab-hint">${escHtml(info.reason || 'comando não executável')}${url ? ' · ' + url : ''}</span>
    </div>`;
  }
  const linha = (info.argv || []).join(' ');
  const pode = !!info.available;
  return `<div class="ab-agent-install" data-install-box="${id}">
    <code class="ab-code">${escHtml(linha)}</code>
    ${pode ? `<button class="ab-btn ab-btn--sm" type="button" data-install="${id}">Instalar</button>`
           : `<span class="ab-hint">${escHtml(info.reason || 'programa do instalador ausente')}</span>`}
    ${url ? `<span class="ab-hint">${url}</span>` : ''}
  </div>`;
}

function agentLoginBlock(agent) {
  const info = agent.login || {};
  const id = escHtml(agent.id);
  const nota = info.note ? `<span class="ab-hint">${escHtml(info.note)}</span>` : '';
  if (info.kind === 'none' || !info.kind) {
    return `<div class="ab-agent-login" data-login-box="${id}">${nota
      || '<span class="ab-hint">esta CLI não tem login próprio</span>'}</div>`;
  }
  const linha = (info.argv || []).join(' ');
  return `<div class="ab-agent-login" data-login-box="${id}">
    <code class="ab-code">${escHtml(linha)}</code>
    ${info.available
      ? `<button class="ab-btn ab-btn--ghost ab-btn--sm" type="button" data-login="${id}">Entrar</button>`
      : `<span class="ab-hint">${escHtml(info.reason || 'CLI ausente no PATH')}</span>`}
    ${nota}
  </div>`;
}

async function renderAgents(force = false) {
  const list = document.getElementById('agents-list');
  const summary = document.getElementById('agents-summary');
  const errorBox = document.getElementById('agents-error');
  const errorMsg = document.getElementById('agents-error-msg');
  if (!list) return;

  // Carregamento explícito e finito; a falha sempre troca este texto por um erro.
  list.setAttribute('aria-busy', 'true');
  list.innerHTML = '<div class="ab-empty">Lendo agentes instalados…</div>';
  if (errorBox) errorBox.hidden = true;

  const policy = await applyExecutionPolicy();
  const res = await api('get_agents', !!force);
  list.setAttribute('aria-busy', 'false');

  if (!res || res.ok !== true) {
    list.innerHTML = '<div class="ab-empty">Sem dados de agentes.</div>';
    if (summary) summary.innerHTML = '';
    if (errorBox) {
      errorBox.hidden = false;
      if (errorMsg) {
        errorMsg.textContent = (res && res.error)
          || 'A descoberta não retornou dados. Verifique o log do aplicativo.';
      }
    }
    return;
  }

  const all = res.agents || [];
  const counts = res.counts || {};
  // Instalados primeiro; as fichas conhecidas e ausentes continuam visíveis porque é
  // nelas que aparece o comando oficial de instalar.
  const agents = all.filter(agent => agent.installed)
    .concat(all.filter(agent => !agent.installed));
  const instalados = all.filter(agent => agent.installed).length;
  const ausentes = all.length - instalados;
  if (summary) {
    summary.innerHTML = [
      ['Encontrados', counts.discovered || instalados],
      ['Conhecidos', all.length],
      ['Sem instalar', ausentes],
    ].map(([label, value]) => `<div class="ab-stat"><span>${escHtml(String(value))}</span> <small>${escHtml(label)}</small></div>`).join('');
  }
  const notFound = document.getElementById('agents-not-found');
  if (notFound) {
    notFound.textContent = ausentes
      ? `${ausentes} CLI(s) conhecidas não estão no PATH. Use "Instalar" para ver o comando oficial.`
      : '';
  }

  const navCount = document.getElementById('agents-navcount');
  if (navCount) navCount.textContent = String(counts.discovered || 0);
  const navDot = document.getElementById('agents-navdot');
  if (navDot) {
    navDot.className = `ab-navdot ab-navdot--${(counts.discovered || 0) > 0 ? 'on' : 'idle'}`;
  }

  if (agents.length === 0) {
    list.innerHTML = '<div class="ab-empty">Nenhuma CLI de agente encontrada nesta '
      + 'máquina. Instale uma (codex, claude, gemini, aider, qwen, kimi…) e clique em '
      + 'Atualizar.</div>';
    return;
  }

  list.innerHTML = agents.map(agent => {
    const badge = AGENT_STATE_BADGE[agent.state] || '<span class="ab-badge ab-badge--off">estado desconhecido</span>';
    const agentName = escHtml(agent.label || agent.id);
    const versionText = agentVersionLabel(agent);
    const detail = (agent.version_detail && agent.version_status !== 'ok') ? agent.version_detail : '';
    const note = escHtml(detail ? `${versionText} — ${detail}` : versionText);
    const noteClass = agent.version_status === 'ok' ? 'ab-agent-note' : 'ab-agent-note ab-agent-note--warn';
    // Distingue por que o agente não roda: política, adaptador ou nada ligado.
    let policyHint = 'execução desligada';
    if (policy && policy.enabled) {
      if (agent.executable_now) policyHint = 'execução liberada';
      else if (!(policy.agents || []).includes(agent.id)) policyHint = 'fora da política';
      else policyHint = 'sem adaptador de execução';
    }
    const launch = agent.launch || {};
    const via = launch.via === 'node-shim' ? 'via node' : (launch.via === 'native' ? 'nativo' : '');
    return `<div class="ab-provider-item">
      <div class="ab-provider-item__icon">${providerLogo(agentName)}</div>
      <div class="ab-provider-item__info">
        <div class="ab-provider-item__name">${escHtml(agent.label || agent.id)} ${badge} ${via ? `<span class="ab-badge ab-badge--api">${escHtml(via)}</span>` : ''}</div>
        <div class="ab-provider-item__sub" title="${escHtml(agent.path || '')}">${escHtml(agent.path || agent.reason || '')}</div>
        <div class="${noteClass}">${note}</div>
        <div class="ab-agent-claims">${escHtml(agentClaims(agent))}</div>
        ${agentInstallBlock(agent)}
        ${agentLoginBlock(agent)}
        <div class="ab-agent-caps" data-caps="${escHtml(agent.id)}" aria-live="polite"></div>
      </div>
      <div class="ab-provider-item__actions">
        <button class="ab-btn ab-btn--ghost ab-btn--sm" type="button"
                data-verify="${escHtml(agent.id)}">Verificar</button>
        <button class="ab-btn ab-btn--ghost ab-btn--sm" type="button"
                data-probe="${escHtml(agent.id)}">Capacidades</button>
        <span class="ab-hint">${escHtml(policyHint)}</span>
      </div>
    </div>`;
  }).join('');

  // Verificar = descobrir de novo (o código 0 do instalador não instala nada).
  list.querySelectorAll('[data-verify]').forEach(btn => {
    btn.addEventListener('click', () => renderAgents(true));
  });

  // Copiar o script oficial: o app nunca executa pipe baixado da internet.
  list.querySelectorAll('[data-copy]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const id = btn.dataset.copy;
      const repositorio = agents.find(a => a.id === id) || {};
      const texto = ((repositorio.install || {}).script) || '';
      try {
        await navigator.clipboard.writeText(texto);
        btn.textContent = 'Copiado';
      } catch (erro) {
        btn.textContent = 'Selecione e copie';
      }
    });
  });

  // Instalar: dois passos — o primeiro só confirma, o segundo executa.
  list.querySelectorAll('[data-install]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const id = btn.dataset.install;
      const box = list.querySelector(`[data-install-box="${id}"]`);
      if (btn.dataset.armed !== '1') {
        btn.dataset.armed = '1';
        btn.textContent = 'Confirmar instalação';
        btn.classList.add('ab-btn--warn');
        if (box) {
          const aviso = document.createElement('span');
          aviso.className = 'ab-hint ab-hint--warn';
          aviso.textContent = ' Vai rodar o comando oficial acima.';
          box.appendChild(aviso);
        }
        return;
      }
      btn.disabled = true;
      btn.textContent = 'Instalando…';
      const res2 = await api('run_agent_install', id, true);
      btn.disabled = false;
      btn.dataset.armed = '';
      btn.classList.remove('ab-btn--warn');
      if (!res2 || res2.ok !== true) {
        btn.textContent = 'Instalar';
        if (box) {
          const falha = document.createElement('span');
          falha.className = 'ab-hint ab-hint--warn';
          falha.textContent = ' ' + ((res2 && res2.error) || 'instalador falhou');
          box.appendChild(falha);
        }
        return;
      }
      // Instalador terminou NÃO significa instalado: quem decide é a descoberta.
      btn.textContent = 'Verificar instalação';
      btn.dataset.armed = '';
      btn.removeAttribute('data-install');
      btn.setAttribute('data-verify', id);
      btn.addEventListener('click', () => renderAgents(true), { once: true });
    });
  });

  // Entrar: abre a CLI de login em terminal próprio; nada é capturado aqui.
  list.querySelectorAll('[data-login]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const id = btn.dataset.login;
      const box = list.querySelector(`[data-login-box="${id}"]`);
      if (btn.dataset.armed !== '1') {
        btn.dataset.armed = '1';
        btn.textContent = 'Confirmar login';
        btn.classList.add('ab-btn--warn');
        return;
      }
      btn.disabled = true;
      const res2 = await api('open_agent_login', id, true);
      btn.disabled = false;
      btn.dataset.armed = '';
      btn.classList.remove('ab-btn--warn');
      btn.textContent = 'Entrar';
      if (box) {
        const aviso = document.createElement('span');
        aviso.className = 'ab-hint';
        aviso.textContent = (res2 && res2.ok) ? ' Janela de login aberta.'
          : ' ' + ((res2 && res2.error) || 'não foi possível abrir o login');
        box.appendChild(aviso);
      }
    });
  });

  list.querySelectorAll('[data-probe]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const id = btn.dataset.probe;
      const box = list.querySelector(`[data-caps="${id}"]`);
      btn.disabled = true;
      if (box) box.textContent = 'Lendo --help…';
      const res = await api('probe_agent_capabilities', id);
      btn.disabled = false;
      if (!box) return;
      if (!res || res.ok !== true) {
        box.textContent = (res && res.error) || 'Não foi possível verificar as capacidades.';
        box.classList.add('ab-agent-note--warn');
        return;
      }
      if (res.help && res.help.status !== 'ok') {
        box.textContent = `help: ${res.help.status}`;
        return;
      }
      const flags = Object.entries(res.flags || {})
        .map(([flag, seen]) => `${escHtml(flag)} ${seen ? '✓' : '✗'}`)
        .join(' · ');
      const forbidden = (res.forbidden_present || []).length
        ? ` · bypass ignorado: ${res.forbidden_present.map(escHtml).join(', ')}` : '';
      const modes = Object.entries(res.modes || {})
        .map(([mode, ok]) => `${escHtml(mode)} ${ok ? '✓' : '✗'}`).join(' · ');
      box.textContent = [flags, modes ? `modos: ${modes}` : '', forbidden]
        .filter(Boolean).join(' · ');
    });
  });
}

// ── Render: Tarefas ─────────────────────────────────────────────────────────

let _jobsTimer = null;

function stopJobsRefresh() {
  if (_jobsTimer) {
    clearTimeout(_jobsTimer);
    _jobsTimer = null;
  }
}

const ACTIVE_JOB_STATES = ['queued', 'running', 'cancel_requested'];

const JOB_STATE_BADGE = {
  queued: 'ab-badge--oauth', running: 'ab-badge--api', cancel_requested: 'ab-badge--off',
  cancelled: 'ab-badge--off', succeeded: 'ab-badge--ok', failed: 'ab-badge--off',
  timed_out: 'ab-badge--off', interrupted: 'ab-badge--off',
};

function jobBadge(state) {
  const cls = JOB_STATE_BADGE[state] || 'ab-badge--off';
  return `<span class="ab-badge ${cls}">${escHtml(state)}</span>`;
}

async function renderPolicyCard() {
  const card = document.getElementById('policy-card');
  const status = document.getElementById('policy-status');
  const box = document.getElementById('policy-agents');
  if (!card) return;

  const state = await api('execution_policy_status');
  const enabled = !!(state && state.enabled);
  // Com política ativa, o card só informa (não some: o usuário precisa saber a validade).
  card.hidden = false;
  if (box && !box.dataset.filled) {
    const agents = (await api('get_agents')) || {};
    const discovered = (agents.agents || []).filter(a => a.state === 'discovered');
    box.innerHTML = discovered.length
      ? discovered.map(a => `
        <label class="ab-check">
          <input type="checkbox" class="policy-agent" value="${escHtml(a.id)}" checked />
          ${escHtml(a.label || a.id)}
        </label>`).join('')
      : '<span class="ab-hint">Nenhum agente descoberto.</span>';
    box.dataset.filled = '1';
  }
  if (status) {
    status.textContent = enabled
      ? `Execução habilitada: ${(state.agents || []).join(', ')} em ${(state.workspace_roots || []).join(', ')} até ${state.expires_at || '—'}`
      : (state && state.reason) || 'Execução desligada: crie a política abaixo.';
    status.classList.toggle('ab-hint--ok', enabled);
  }
}

async function createPolicyFromForm() {
  const approve = document.getElementById('policy-approve');
  const status = document.getElementById('policy-status');
  if (!approve || !approve.checked) {
    if (status) status.textContent = 'Marque "Autorizo criar esta política de execução".';
    return;
  }
  const agents = [...document.querySelectorAll('.policy-agent:checked')].map(i => i.value);
  const root = document.getElementById('policy-root')?.value || '';
  const days = parseInt(document.getElementById('policy-days')?.value || '7', 10);
  const timeout = parseInt(document.getElementById('policy-timeout')?.value || '300', 10);
  const res = await api('create_execution_policy', agents, [root], days, timeout, true);
  if (res && res.ok) {
    toast('Política de execução criada.', 'ok');
    if (status) status.textContent = `Execução habilitada até ${res.expires_at}.`;
    document.getElementById('policy-approve').checked = false;
    await renderRunPreview();
  } else {
    const msg = (res && res.error) || 'Não foi possível criar a política.';
    toast(msg, 'error');
    if (status) status.textContent = msg;
  }
}


// ── R2: resultados guardados ─────────────────────────────────────────────────

let _resultSelecionado = '';

async function renderResultsCard() {
  const resumo = document.getElementById('results-summary');
  const lista = document.getElementById('results-list');
  const toggle = document.getElementById('results-enabled');
  if (!resumo || !lista || !toggle) return;
  const estado = await api('results_status');
  if (!estado || estado.ok !== true) {
    resumo.textContent = 'Não foi possível ler os resultados: ' + ((estado && estado.error) || 'erro');
    return;
  }
  toggle.checked = estado.enabled === true;
  const itens = estado.items || [];
  resumo.textContent = estado.enabled
    ? `${itens.length} resultado(s) · ${estado.counts.bytes} bytes · ` +
      `retenção ${estado.settings.retention_days} dias · ${estado.counts.redacted} com redação`
    : 'Desligado: nada é gravado. Ligar exige seu consentimento e vale por job.';
  lista.innerHTML = itens.length
    ? itens.map(item => `<div class="ab-agent-note">
        <button class="ab-btn ab-btn--ghost ab-btn--sm" type="button" data-result-open="${escHtml(item.id)}">
          ${escHtml(item.agent)} · ${item.bytes} bytes · ${new Date(item.created_at * 1000).toLocaleString('pt-BR')}
        </button>
        job ${escHtml(String(item.job_id).slice(0, 12))}${item.redacted ? ' · redigido' : ''}
      </div>`).join('')
    : '<div class="ab-hint">Nenhum resultado guardado.</div>';
  lista.querySelectorAll('[data-result-open]').forEach(btn => {
    btn.addEventListener('click', () => abrirResultado(btn.dataset.resultOpen));
  });
}

async function abrirResultado(id) {
  const saida = document.getElementById('results-content');
  const acoes = document.getElementById('results-actions');
  const res = await api('results_read', id);
  if (!saida) return;
  if (!res || res.ok !== true) {
    saida.hidden = false;
    saida.textContent = (res && res.error) || 'Não foi possível ler o resultado.';
    if (acoes) acoes.hidden = true;
    return;
  }
  _resultSelecionado = id;
  saida.hidden = false;
  saida.textContent = res.content;
  if (acoes) acoes.hidden = false;
}

function wireResultsCard() {
  document.getElementById('results-enabled')?.addEventListener('change', async (event) => {
    const res = await api('results_set_enabled', event.target.checked);
    if (!res || res.ok !== true) {
      toast((res && res.error) || 'Não foi possível alterar o armazenamento.', 'error');
    } else {
      toast(res.enabled ? 'Armazenamento de resultados ligado.' : 'Armazenamento desligado.', 'success');
    }
    await renderResultsCard();
  });
  document.getElementById('btn-results-delete')?.addEventListener('click', async () => {
    if (!_resultSelecionado) return;
    const res = await api('results_delete', _resultSelecionado);
    if (res && res.ok) {
      toast('Resultado excluído.', 'success');
      _resultSelecionado = '';
      const saida = document.getElementById('results-content');
      if (saida) { saida.hidden = true; saida.textContent = ''; }
      const acoes = document.getElementById('results-actions');
      if (acoes) acoes.hidden = true;
    } else {
      toast((res && res.error) || 'Não foi possível excluir.', 'error');
    }
    await renderResultsCard();
  });
  document.getElementById('btn-results-export')?.addEventListener('click', async () => {
    if (!_resultSelecionado) return;
    const res = await api('results_export', _resultSelecionado);
    if (res && res.ok) {
      const saida = document.getElementById('results-content');
      if (saida) { saida.hidden = false; saida.textContent = JSON.stringify(res.export, null, 2); }
      toast('Exportação com redação aplicada.', 'success');
    } else {
      toast((res && res.error) || 'Não foi possível exportar.', 'error');
    }
  });
}

async function renderJobs() {
  await applyExecutionPolicy();
  stopJobsRefresh();
  const list = document.getElementById('jobs-list');
  const summary = document.getElementById('jobs-summary');
  const errorBox = document.getElementById('jobs-error');
  const errorMsg = document.getElementById('jobs-error-msg');
  if (!list) return;

  renderPolicyCard();
  list.setAttribute('aria-busy', 'true');
  list.innerHTML = '<div class="ab-empty">Lendo tarefas…</div>';
  if (errorBox) errorBox.hidden = true;

  const res = await api('get_jobs', 100);
  list.setAttribute('aria-busy', 'false');

  if (!res || res.ok !== true) {
    list.innerHTML = '<div class="ab-empty">Sem dados de tarefas.</div>';
    if (summary) summary.innerHTML = '';
    if (errorBox) {
      errorBox.hidden = false;
      if (errorMsg) errorMsg.textContent = (res && res.error) || 'Falha ao ler as tarefas.';
    }
    return;
  }

  const jobs = res.jobs || [];
  const counts = jobs.reduce((acc, job) => {
    acc[job.state] = (acc[job.state] || 0) + 1; return acc;
  }, {});
  if (summary) {
    summary.innerHTML = [
      ['Total', jobs.length],
      ['Rodando', counts.running || 0],
      ['Falhas', (counts.failed || 0) + (counts.timed_out || 0) + (counts.interrupted || 0)],
    ].map(([label, value]) => `<div class="ab-stat"><span>${escHtml(String(value))}</span> <small>${escHtml(label)}</small></div>`).join('');
  }

  const navCount = document.getElementById('jobs-navcount');
  if (navCount) navCount.textContent = String(jobs.length);
  const navDot = document.getElementById('jobs-navdot');
  if (navDot) navDot.className = `ab-navdot ab-navdot--${jobs.length ? 'on' : 'idle'}`;

  if (jobs.length === 0) {
    list.innerHTML = '<div class="ab-empty">Nenhuma tarefa ainda. Use a prévia abaixo para ver o que rodaria.</div>';
    return;
  }

  list.innerHTML = jobs.map(job => {
    const cancellable = job.state === 'queued' || job.state === 'running';
    return `<div class="ab-provider-item">
      <div class="ab-provider-item__icon">${escHtml((job.agent || '?').charAt(0).toUpperCase())}</div>
      <div class="ab-provider-item__info">
        <div class="ab-provider-item__name">${escHtml(String(job.id).slice(0, 12))} ${jobBadge(job.state)}</div>
        <div class="ab-provider-item__sub">${escHtml(job.agent || '')} · ${escHtml(job.updated || '')}</div>
        ${job.failure_kind ? `<div class="ab-agent-note ab-agent-note--warn">falha: ${escHtml(job.failure_kind)}${job.failure_hint ? ' — ' + escHtml(job.failure_hint) : ''}</div>` : ''}
      </div>
      <div class="ab-provider-item__actions">
        ${cancellable ? `<button class="ab-btn ab-btn--ghost ab-btn--sm" type="button" data-cancel="${escHtml(job.id)}">Cancelar</button>` : ''}
      </div>
    </div>`;
  }).join('');

  // Enquanto houver tarefa ativa, a lista se atualiza sozinha (e só então).
  if (_currentScreen === 'jobs' && jobs.some(job => ACTIVE_JOB_STATES.includes(job.state))) {
    _jobsTimer = setTimeout(renderJobs, 2500);
  }

  list.querySelectorAll('[data-cancel]').forEach(btn => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      const res = await api('cancel_job', btn.dataset.cancel);
      btn.disabled = false;
      if (res && res.ok) toast(`Cancelamento: ${res.state}`, 'success');
      else toast((res && res.error) || 'Não foi possível cancelar.', 'error');
      renderJobs();
    });
  });
}

async function renderRunPreview() {
  const preview = document.getElementById('run-preview');
  const titulo = document.getElementById('policy-title');
  if (titulo) {
    titulo.textContent = policy && policy.enabled ? 'Política ativa' : 'Habilitar execução';
  }
  const desc = document.getElementById('policy-desc');
  if (desc) {
    desc.textContent = policy && policy.enabled
      ? 'Já existe política válida. O formulário abaixo cria uma nova e substitui a atual.'
      : 'Executar exige uma política criada por você: quais agentes, quais diretórios, '
        + 'qual teto e até quando vale. Sem ela nada roda.';
  }
  const gate = document.getElementById('run-gate');
  const execute = document.getElementById('btn-execute-run');
  if (!preview) return;

  const agent = document.getElementById('run-agent')?.value || '';
  const mode = document.getElementById('run-mode')?.value || 'delegate';
  const workspace = document.getElementById('run-workspace')?.value || '';
  const prompt = document.getElementById('run-prompt')?.value || '';
  const timeout = parseInt(document.getElementById('run-timeout')?.value || '300', 10);

  preview.textContent = 'Montando prévia…';
  if (execute) execute.disabled = true;

  const res = await api('preview_agent_run', agent, mode, workspace, prompt, timeout);
  if (!res) {
    preview.textContent = 'A prévia não respondeu. Verifique o log do aplicativo.';
    return;
  }
  if (res.ok !== true) {
    preview.textContent = res.error || 'Não foi possível montar a prévia.';
    if (gate) gate.textContent = res.modes ? `Modos disponíveis: ${Object.keys(res.modes).join(', ')}` : '';
    return;
  }
  preview.textContent = [
    `argv: ${res.argv.join(' ')}`,
    `cwd: ${res.cwd}`,
    `timeout: ${res.timeout_seconds}s · saída máx: ${res.max_output_bytes} bytes`,
    res.stdin_prompt ? 'prompt: enviado por stdin (não aparece em argv)' : 'prompt: em argv',
    ...(res.warnings || []),
  ].join('\n');
  const approve = document.getElementById('run-approve');
  if (gate) gate.textContent = res.blocked_reason || _policyLabel(res);
  if (approve) {
    approve.disabled = !res.execution_enabled;
    approve.checked = false;
    // Botão desabilitado sem motivo é beco sem saída: dizer o que falta.
    approve.title = res.execution_enabled
      ? 'Marque para liberar o botão Executar'
      : (res.blocked_reason || 'Crie a política de execução para liberar');
  }
  if (execute) {
    execute.disabled = true;   // só habilita com aprovação marcada
    execute.title = res.execution_enabled ? 'Marque a autorização para executar'
                                          : (res.blocked_reason || 'Execução desativada');
  }
}

function _policyLabel(res) {
  if (!res.execution_enabled) return 'execução desativada: crie uma política de execução';
  return res.policy_source ? `política ativa: ${res.policy_source}` : 'política ativa';
}

async function submitRun() {
  const execute = document.getElementById('btn-execute-run');
  const approve = document.getElementById('run-approve');
  if (!execute || execute.disabled) return;
  execute.disabled = true;
  const res = await api('submit_agent_run',
    document.getElementById('run-agent')?.value || '',
    document.getElementById('run-mode')?.value || 'delegate',
    document.getElementById('run-workspace')?.value || '',
    document.getElementById('run-prompt')?.value || '',
    Boolean(approve && approve.checked));
  if (res && res.ok) {
    toast(`Tarefa enfileirada: ${String(res.job_id).slice(0, 12)}`, 'success');
    renderJobs();
  } else {
    toast((res && (res.reason || res.error)) || 'Não foi possível executar.', 'error');
    if (approve) approve.checked = false;
  }
}

async function populateRunAgents() {
  const select = document.getElementById('run-agent');
  if (!select) return;
  const res = await api('get_agents');
  if (!res || res.ok !== true) return;
  const discovered = (res.agents || []).filter(a => a.state === 'discovered');
  select.innerHTML = discovered.length
    ? discovered.map(a => `<option value="${escHtml(a.id)}">${escHtml(a.label)}</option>`).join('')
    : '<option value="">nenhum agente lançável</option>';
}

// ── Render: Revisões (F6) ───────────────────────────────────────────────────

function _reviewWorkspace() {
  return document.getElementById('review-workspace')?.value?.trim() || '';
}

function _reviewOutput(text) {
  const out = document.getElementById('review-output');
  if (out) out.textContent = text;
}

async function renderReviews() {
  const out = document.getElementById('review-output');
  if (out && !out.textContent.trim()) out.textContent = 'Nada analisado ainda.';
}

async function analyzeReview() {
  const button = document.getElementById('btn-analyze-review');
  const raw = document.getElementById('review-input')?.value || '';
  if (!raw.trim()) {
    toast('Cole a lista de findings em JSON.', 'error');
    return;
  }
  if (button) button.disabled = true;
  _reviewOutput('Analisando…');
  const res = await api('analyze_review', raw, _reviewWorkspace());
  if (button) button.disabled = false;
  if (!res || res.ok !== true) {
    _reviewOutput(`Erro: ${(res && res.error) || 'falha ao analisar'}`);
    return;
  }
  _reviewOutput(res.markdown || '');
  toast(`${res.total} achado(s) · ${res.counts.unverified} sem linha confirmada`, 'success');
}

async function synthesizeConsensus() {
  const button = document.getElementById('btn-consensus');
  const raw = document.getElementById('consensus-input')?.value || '';
  if (!raw.trim()) {
    toast('Cole a lista de opiniões em JSON.', 'error');
    return;
  }
  if (button) button.disabled = true;
  _reviewOutput('Sintetizando…');
  const res = await api('synthesize_consensus', raw, _reviewWorkspace());
  if (button) button.disabled = false;
  if (!res || res.ok !== true) {
    _reviewOutput(`Erro: ${(res && res.error) || 'falha ao sintetizar'}`);
    return;
  }
  _reviewOutput(res.markdown || '');
  const label = { approved: 'aprovado', rejected: 'reprovado',
                  divergent: 'divergente', insufficient: 'insuficiente' }[res.decision] || res.decision;
  toast(`Consenso: ${label} — decisão humana`, res.decision === 'approved' ? 'success' : 'error');
}

// ── Render: Workflows (F6) ────────────────────────────────────────────────

function _workflowOutput(text) {
  const out = document.getElementById('workflow-plan');
  if (out) out.textContent = text;
}

async function renderWorkflows() {
  const out = document.getElementById('workflow-plan');
  if (out && !out.textContent.trim()) out.textContent = 'Nenhum workflow validado ainda.';
}

async function planWorkflow() {
  const button = document.getElementById('btn-plan-workflow');
  const raw = document.getElementById('workflow-input')?.value || '';
  if (!raw.trim()) {
    toast('Cole a especificação do workflow em JSON.', 'error');
    return;
  }
  if (button) button.disabled = true;
  _workflowOutput('Validando…');
  const res = await api('plan_workflow', raw);
  if (button) button.disabled = false;
  if (!res || res.ok !== true) {
    _workflowOutput(`Erro: ${(res && res.error) || 'falha ao validar'}`);
    return;
  }
  _workflowOutput(res.markdown || '');
  toast(`${res.tasks ?? res.order.length} tarefa(s) em ${res.waves.length} onda(s) — não executado`, 'success');
}

// ── Render: MCP (F6) ──────────────────────────────────────────────────────

const MCP_KIND_LABEL = { read: 'leitura', mutate: 'mutação' };

async function renderMcp() {
  const summary = document.getElementById('mcp-summary');
  const command = document.getElementById('mcp-command');
  const install = document.getElementById('mcp-install');
  const list = document.getElementById('mcp-tools');
  const dot = document.getElementById('mcp-navdot');
  if (!list) return;

  list.setAttribute('aria-busy', 'true');
  const res = await api('get_mcp_status');
  list.setAttribute('aria-busy', 'false');

  if (!res || res.ok !== true) {
    const reason = (res && res.error) || 'servidor local indisponível';
    if (summary) summary.textContent = reason.includes('Failed to fetch')
      ? 'Não foi possível falar com o AI Bridge local. Abra o aplicativo e tente Atualizar.'
      : `Erro ao ler o servidor MCP: ${reason}`;
    list.innerHTML = '';
    return;
  }

  const sdk = res.sdk || {};
  if (summary) {
    summary.textContent = sdk.available
      ? `Servidor pronto · transporte ${res.transport} · SDK ${sdk.version || 'instalado'}`
      : `SDK do MCP não instalado · transporte ${res.transport}`;
  }
  if (command) command.textContent = `comando: ${res.command}`;
  if (install) install.textContent = res.install_hint ? `instalar: ${res.install_hint}` : '';
  if (dot) dot.className = `ab-navdot ab-navdot--${sdk.available ? 'on' : 'idle'}`;

  list.innerHTML = (res.tools || []).map(tool => `
    <div class="ab-provider-item">
      <div class="ab-provider-item__icon">${escHtml((tool.kind === 'mutate' ? 'M' : 'R'))}</div>
      <div class="ab-provider-item__info">
        <div class="ab-provider-item__name">${escHtml(tool.name)}</div>
        <div class="ab-provider-item__sub">${escHtml(tool.description || '')}</div>
      </div>
      <div class="ab-provider-item__actions">
        <span class="ab-badge ${tool.kind === 'mutate' ? 'ab-badge--off' : 'ab-badge--ok'}">${escHtml(MCP_KIND_LABEL[tool.kind] || tool.kind)}</span>
      </div>
    </div>`).join('');
}

// ── Workspaces autorizados (F6) ───────────────────────────────────────────

async function populateWorkspaces() {
  const list = document.getElementById('workspaces');
  if (!list) return;
  const res = await api('get_workspaces');
  if (!res || res.ok !== true) return;
  const items = (res.workspaces || []).filter(item => item.exists !== false);
  list.innerHTML = items.map(item =>
    `<option value="${escHtml(item.path)}">${escHtml(item.label || item.path)}</option>`).join('');
}

async function saveWorkspace() {
  const input = document.getElementById('review-workspace');
  const path = input?.value?.trim() || '';
  if (!path) {
    toast('Informe o caminho do workspace.', 'error');
    return;
  }
  const button = document.getElementById('btn-save-workspace');
  if (button) button.disabled = true;
  const res = await api('add_workspace', path);
  if (button) button.disabled = false;
  if (!res || res.ok !== true) {
    toast((res && res.error) || 'Não foi possível autorizar o caminho.', 'error');
    return;
  }
  const entry = res.workspace || {};
  toast(`Workspace autorizado: ${entry.label || entry.path}`, 'success');
  populateWorkspaces();
}

// Aguarda o callback OAuth e atualiza a UI sozinho quando a sessão chegar.
async function pollOauth(name, tries = 90) {
  for (let i = 0; i < tries; i++) {
    await new Promise(resolve => setTimeout(resolve, 2000));
    const st = await api('oauth_status', name);
    if (st && st.ok && st.auth && st.auth.connected) {
      toast(`Login concluído — ${name} conectado.`, 'success');
      await refresh();
      renderProviders();
      if (_currentScreen === 'add') syncAuthUi({ kind: 'oauth', source: 'codex', status: st.auth });
      return;
    }
  }
}

// ── Logs persistidos ──────────────────────────────────────────────────────────

async function renderLogs() {
  const res = await api('get_logs', 100);
  const list = document.getElementById('logs-list');
  const pathEl = document.getElementById('logs-path');
  if (pathEl) pathEl.textContent = res && res.dir ? `Arquivo: ${res.dir}\\events.jsonl` : '';
  if (!list) return;
  const aviso = document.getElementById('logs-warning');
  if (aviso) {
    // Sem isto a tela fica vazia para sempre quando o log não pode ser gravado.
    aviso.hidden = !!(res && res.ok && res.writable);
    aviso.textContent = (res && res.write_error)
      ? `Não foi possível gravar os eventos: ${res.write_error}`
      : '';
  }
  if (!res || !res.ok) { list.innerHTML = '<div class="ab-hint">Não foi possível ler os logs.</div>'; return; }
  const rows = res.events || [];
  list.innerHTML = rows.length
    ? rows.map(ev => {
        const time = new Date(ev.ts * 1000).toLocaleString('pt-BR');
        return `<div class="ab-events__row">
          <span class="ab-events__time">${time}</span>
          <span class="ab-events__path">${escHtml(ev.provider || '')} ${escHtml(ev.method)} ${escHtml(ev.path)}</span>
          <span class="ab-events__status ${ev.status >= 400 ? 'is-error' : ''}">${ev.status}</span>
          <span class="ab-events__ms">${ev.ms} ms</span>
        </div>`;
      }).join('')
    : '<div class="ab-hint">Nenhum evento persistido ainda.</div>';
}

// ── Monitoramento ──────────────────────────────────────────────────────────────

function formatUptime(seconds) {
  const s = Number(seconds) || 0;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h ? `${h}h ${m}m` : `${m}m`;
}

async function renderMonitor() {
  const res = await api('get_metrics');
  const stats = document.getElementById('monitor-stats');
  const events = document.getElementById('monitor-events');
  if (!res || !res.ok) {
    if (events) events.innerHTML = '<div class="ab-hint">Não foi possível ler as métricas.</div>';
    return;
  }
  // Sem requisição não existe "0 ms": zero sugere medição, e não há o que medir.
  const houve = (res.requests || 0) > 0;
  if (stats) {
    const topo = (Object.entries(res.by_provider || {}).sort((a, b) => b[1] - a[1])[0] || ['—'])[0];
    stats.innerHTML =
      `<div class="ab-stat"><span>${res.requests ?? 0}</span><small>requisições</small></div>` +
      `<div class="ab-stat"><span>${res.errors ?? 0}</span><small>erros</small></div>` +
      `<div class="ab-stat"><span>${houve ? escHtml(String(topo)) : '—'}</span><small>top provedor</small></div>` +
      `<div class="ab-stat"><span>${houve ? `${res.avg_ms ?? 0} ms` : '—'}</span><small>latência média</small></div>` +
      `<div class="ab-stat"><span>${formatUptime(res.uptime_s)}</span><small>ativo</small></div>` +
      `<div class="ab-stat"><span>${res.running ? 'on' : 'off'}</span><small>proxy${res.port ? ' · ' + res.port : ''}</small></div>`;
  }
  const nota = document.getElementById('monitor-note');
  if (nota) {
    nota.textContent = houve
      ? ''
      : 'Nenhuma requisição medida ainda: os números aparecem quando o proxy atender.';
  }
  if (events) {
    const rows = (res.events || []).slice(0, 20);
    events.innerHTML = rows.length
      ? rows.map(ev => {
          const time = new Date(ev.ts * 1000).toLocaleTimeString('pt-BR');
          return `<div class="ab-events__row">
            <span class="ab-events__time">${time}</span>
            <span class="ab-events__path">${escHtml(ev.method)} ${escHtml(ev.path)}</span>
            <span class="ab-events__status ${ev.status >= 400 ? 'is-error' : ''}">${ev.status}</span>
            <span class="ab-events__ms">${ev.ms} ms</span>
          </div>`;
        }).join('')
      : '<div class="ab-hint">Nenhuma requisição registrada ainda.</div>';
  }
}

// ── Configurações ─────────────────────────────────────────────────────────────

// ── R1: tokens de acesso ao proxy ────────────────────────────────────────────

const AUTH_ESTADO = { ativo: 'ativo', revoked: 'revogado', expired: 'expirado' };

async function renderAuthCard() {
  const resumo = document.getElementById('auth-summary');
  const list = document.getElementById('auth-tokens');
  if (!resumo || !list) return;
  const res = await api('auth_status');
  if (!res || res.ok !== true) {
    resumo.textContent = 'Não foi possível ler os tokens: ' + ((res && res.error) || 'erro');
    return;
  }
  const tokens = res.tokens || [];
  resumo.textContent = res.enforced
    ? `Autenticação exigida: ${res.counts.active} token(s) ativo(s) em ${res.file}`
    : 'Nenhum token ativo: o proxy recusa todas as requisições até criar um.';
  list.innerHTML = tokens.length
    ? tokens.map(item => `<div class="ab-agent-note">
        ${escHtml(item.name)} · ${escHtml(AUTH_ESTADO[item.state] || item.state)} ·
        escopos: ${escHtml((item.scopes || []).join(', '))}
        ${item.expires_at ? ' · expira ' + new Date(item.expires_at * 1000).toLocaleDateString('pt-BR') : ''}
        ${item.state === 'active' ? ` <button class="ab-btn ab-btn--ghost ab-btn--sm" type="button" data-auth-revoke="${escHtml(item.name)}">Revogar</button>` : ''}
      </div>`).join('')
    : '<div class="ab-hint">Nenhum token criado ainda.</div>';
  list.querySelectorAll('[data-auth-revoke]').forEach(btn => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      const done = await api('auth_revoke_token', btn.dataset.authRevoke);
      if (done && done.ok) { toast(`Token ${done.revoked} revogado.`, 'success'); }
      else { toast((done && done.error) || 'Não foi possível revogar.', 'error'); }
      await renderAuthCard();
    });
  });
}

function wireAuthCard() {
  document.getElementById('btn-auth-refresh')?.addEventListener('click', () => renderAuthCard());
  document.getElementById('btn-auth-create')?.addEventListener('click', async () => {
    const nome = (document.getElementById('auth-name')?.value || '').trim();
    const dias = parseInt(document.getElementById('auth-days')?.value || '0', 10) || 0;
    const saida = document.getElementById('auth-secret');
    if (!nome) { if (saida) saida.textContent = 'Dê um nome ao token (ex.: claude-code).'; return; }
    const criado = await api('auth_create_token', nome, null, dias);
    if (!criado || criado.ok !== true) {
      if (saida) saida.textContent = (criado && criado.error) || 'Não foi possível criar.';
      return;
    }
    // O segredo aparece uma vez; depois só existe o hash.
    if (saida) {
      saida.textContent = `Token ${criado.token.name} criado — copie agora, não será mostrado de novo: ${criado.secret}`;
    }
    toast('Token criado. Copie o valor exibido.', 'success');
    await renderAuthCard();
  });
}

async function renderSettings() {
  const res = await api('get_settings');
  if (!res || !res.ok) return;
  const settings = res.settings || {};
  const start = document.getElementById('set-start-with-windows');
  const close = document.getElementById('set-close-to-tray');
  if (start) start.checked = !!settings.start_with_windows;
  if (close) close.checked = !!settings.close_to_tray;
  const proxyEl = document.getElementById('settings-proxy');
  if (proxyEl) proxyEl.textContent = res.port ? `ativo · porta ${res.port}` : 'parado';
}

// ── Wizard (Adicionar provedor em 2 passos) ───────────────────────────────────

let _addStep = 1;
let _selectedEntry = null;

function showAddStep(step) {
  _addStep = step;
  const layout = document.getElementById('wizard-layout');
  if (layout) {
    layout.classList.toggle('is-step1', step === 1);
    layout.classList.toggle('is-step2', step === 2);
  }
  document.querySelectorAll('.ab-step').forEach(el => {
    const n = Number(el.dataset.step);
    el.classList.toggle('is-active', n === step);
    el.classList.toggle('is-done', n < step);
  });
  const main = document.querySelector('.ab-main');
  if (main) main.scrollTop = 0;
  if (step === 2) renderModelPreview();
}

function renderSummary(entry) {
  const nameEl = document.getElementById('selected-name');
  const metaEl = document.getElementById('selected-meta');
  const iconEl = document.getElementById('selected-icon');
  if (!entry) {
    if (nameEl) nameEl.textContent = 'Nenhum provedor selecionado';
    if (metaEl) metaEl.textContent = 'Volte ao passo 1 para escolher.';
    if (iconEl) iconEl.textContent = '•';
    return;
  }
  const label = entry.label || entry.name || entry.id || 'Provedor';
  const kind = entry.kind === 'oauth' ? `OAuth · ${entry.source || ''}` :
               entry.kind === 'custom' ? 'API personalizada' : 'API key';
  const bits = [kind, entry.base_url || (entry.kind === 'oauth' ? 'sessão da CLI' : ''),
                entry.protocol ? `protocolo ${entry.protocol}` : ''].filter(Boolean);
  if (nameEl) nameEl.textContent = label;
  if (metaEl) metaEl.textContent = bits.join(' · ');
  if (iconEl) iconEl.textContent = label.trim().charAt(0).toUpperCase();
}

function renderModelPreview() {
  const chips = document.getElementById('model-preview-chips');
  if (!chips) return;
  let ids = selectedModelLines()
    ? selectedModelLines().split('\n').map(line => line.split('|')[0].trim())
    : (document.getElementById('f-models')?.value || '').split('\n').map(l => l.trim()).filter(Boolean);
  ids = ids.filter(Boolean);
  if (!ids.length) {
    chips.innerHTML = '<span class="ab-hint">Nenhum modelo ainda — use “Buscar modelos” ou preencha a lista.</span>';
    return;
  }
  const shown = ids.slice(0, 8);
  chips.innerHTML = shown.map(id => `<span class="ab-chip">${escHtml(id)}</span>`).join('') +
    (ids.length > shown.length ? `<span class="ab-chip ab-chip--more">+${ids.length - shown.length}</span>` : '');
}

// ── Render: Add/Edit provider ─────────────────────────────────────────────────

async function renderAdd(editName) {
  const titleEl = document.getElementById('add-screen-title');
  const saveLabel = document.getElementById('save-label');
  if (titleEl) titleEl.textContent = editName ? 'Editar Provedor' : 'Novo Provedor';
  if (saveLabel) saveLabel.classList.add('hidden');

  // Reset form
  const form = document.getElementById('add-form');
  if (form) form.reset();
  const testResult = document.getElementById('test-result');
  if (testResult) { testResult.hidden = true; testResult.textContent = ''; }
  _selectedEntry = null;
  renderSummary(null);
  syncAuthUi(null);
  showAddStep(editName ? 2 : 1);

  // Catálogo de provedores (menu "Escolha o provedor")
  const catalogEl = document.getElementById('provider-catalog');
  if (catalogEl) {
    const res = await api('get_catalog');
    const entries = (res && res.catalog) ? res.catalog : [];
    const groups = [
      ['oauth', 'Assinaturas (OAuth)'],
      ['api_key', 'API key'],
      ['custom', 'Personalizado'],
    ];
    const badge = (entry) => entry.kind === 'oauth'
      ? (entry.source || 'oauth')
      : entry.kind === 'custom' ? 'custom' : 'api key';
    const render = (filter = '') => {
      const q = filter.trim().toLowerCase();
      catalogEl.innerHTML = groups.map(([kind, title]) => {
        const items = entries.filter(e => e.kind === kind && (
          !q || `${e.label} ${e.description} ${e.source || ''}`.toLowerCase().includes(q)
        ));
        if (!items.length) return '';
        return `<div class="ab-catalog__group">${title}</div>` + items.map(e =>
          `<button type="button" class="ab-catalog__item" data-entry="${escHtml(e.id)}">
             <span class="ab-catalog__label">${escHtml(e.label)}</span>
             <span class="ab-catalog__badge ab-catalog__badge--${e.kind}">${escHtml(badge(e))}</span>
             <span class="ab-catalog__desc">${escHtml(e.description || '')}</span>
           </button>`).join('');
      }).join('');
      catalogEl.querySelectorAll('[data-entry]').forEach(btn => {
        btn.addEventListener('click', () => applyCatalogEntry(entries.find(e => e.id === btn.dataset.entry)));
      });
    };
    render();
    const search = document.getElementById('catalog-search');
    if (search) search.oninput = () => render(search.value);
  }

  // Load existing provider data for editing
  if (editName) {
    const detail = await api('get_provider_detail', editName);
    if (detail && detail.ok) {
      const fName = document.getElementById('f-name');
      const fUrl = document.getElementById('f-url');
      const fKey = document.getElementById('f-key');
      const fModels = document.getElementById('f-models');
      if (fName) fName.value = detail.name || editName;
      if (fUrl) fUrl.value = detail.base_url || '';
      if (fKey) {
        fKey.value = '';
        if (detail.has_key) {
          fKey.placeholder = '••••••••';
          if (saveLabel) saveLabel.classList.remove('hidden');
        }
      }
      if (fModels) fModels.value = detail.models_raw || (detail.models || []).map(m =>
        typeof m === 'string' ? m : `${m.id}|${m.label || m.name || m.id}`
      ).join('\n');
      const fProtocol = document.getElementById('f-protocol');
      if (fProtocol) fProtocol.value = detail.protocol || '';
      const fEnvKey = document.getElementById('f-env-key');
      if (fEnvKey) fEnvKey.value = detail.env_key || '';
      renderSummary({
        label: detail.name,
        kind: (detail.auth || {}).kind === 'oauth' ? 'oauth' : 'api_key',
        source: (detail.auth || {}).source || '',
        base_url: detail.base_url || '',
        protocol: detail.protocol || '',
      });
      renderModelPreview();
      syncAuthUi({ ...(detail.auth || { kind: 'api_key' }), status: detail.auth_status });
    }
  }
}

// ── OAuth helpers ────────────────────────────────────────────────────────────

function currentAuth() {
  const kind = document.getElementById('f-auth-kind')?.value || 'api_key';
  if (kind === 'oauth') return { kind: 'oauth', source: document.getElementById('f-oauth-source')?.value || 'codex' };
  if (kind === 'cookie') return { kind: 'cookie' };
  return null;
}

function syncAuthUi(auth) {
  const kind = (auth && (auth.kind === 'oauth' || auth.kind === 'cookie')) ? auth.kind : 'api_key';
  const kindSel = document.getElementById('f-auth-kind');
  if (kindSel) kindSel.value = kind;
  if (auth && auth.source) {
    const srcSel = document.getElementById('f-oauth-source');
    if (srcSel) srcSel.value = auth.source;
  }
  document.getElementById('f-key-row')?.classList.toggle('hidden', kind !== 'api_key');
  document.getElementById('f-oauth-row')?.classList.toggle('hidden', kind !== 'oauth');
  document.getElementById('f-cookie-row')?.classList.toggle('hidden', kind !== 'cookie');
  const cookieEl = document.getElementById('f-cookie');
  if (cookieEl && kind === 'cookie') {
    cookieEl.value = '';
    cookieEl.placeholder = (auth && auth.has_cookie)
      ? 'Cookie salvo — deixe em branco para manter'
      : 'cole aqui o cookie exportado';
  }
  const statusEl = document.getElementById('oauth-status');
  if (statusEl) {
    const st = auth && auth.status;
    if (kind !== 'oauth') statusEl.textContent = '';
    else if (st && st.connected) statusEl.textContent = `Sessão encontrada (${st.source})${st.expired ? ' — expirada, será renovada' : ''}`;
    else statusEl.textContent = 'Sem sessão — use “Entrar com…” ou faça login na CLI.';
  }
}

function applyCatalogEntry(entry) {
  if (!entry) return;
  if (entry.kind === 'oauth') syncAuthUi({ kind: 'oauth', source: entry.source });
  else syncAuthUi({ kind: 'api_key' });
  const name = document.getElementById('f-name');
  const url = document.getElementById('f-url');
  const models = document.getElementById('f-models');
  const protocol = document.getElementById('f-protocol');
  if (name) name.value = entry.kind === 'custom' ? '' : entry.label;
  if (url) url.value = entry.base_url || '';
  if (models) models.value = entry.models || '';
  if (protocol) protocol.value = entry.protocol || '';
  const envKey = document.getElementById('f-env-key');
  if (envKey) envKey.value = entry.env_key || '';
  _discoveredModels = [];
  renderModelPicker();
  const status = document.getElementById('models-status');
  if (status) status.textContent = '';
  _selectedEntry = entry;
  renderSummary(entry);
  showAddStep(2);
  renderModelPreview();
  if (name) name.focus();
}

let _discoveredModels = [];

function renderModelPicker() {
  const box = document.getElementById('model-picker');
  if (!box) return;
  const onlyFree = document.getElementById('only-free')?.checked;
  const uniqueModels = Array.from(new Map(
    _discoveredModels.filter(m => m && m.id).map(m => [m.id, m])
  ).values());
  const models = uniqueModels.filter(m => !onlyFree || m.free);
  if (!uniqueModels.length) {
    box.classList.add('hidden');
    box.innerHTML = '';
    return;
  }
  box.classList.remove('hidden');
  box.innerHTML = models.length
    ? models.map(m => `<label class="ab-catalog__item">
        <input type="checkbox" data-model="${escHtml(m.id)}" checked />
        <span class="ab-catalog__label">${escHtml(m.id)}</span>
        ${m.free ? '<span class="ab-catalog__badge ab-catalog__badge--custom">grátis</span>' : ''}
      </label>`).join('')
    : '<div class="ab-label-hint px-1 py-2">Nenhum modelo para este filtro.</div>';
}

function selectedModelLines() {
  const boxes = [...document.querySelectorAll('#model-picker input[data-model]:checked')];
  if (!boxes.length) return '';
  const byId = new Map(_discoveredModels.filter(m => m && m.id).map(m => [m.id, m]));
  return boxes.map(box => {
    const model = byId.get(box.dataset.model);
    const label = model && model.label && model.label !== model.id ? `|${model.label}` : '';
    return `${box.dataset.model}${label}`;
  }).join('\n');
}

// ── State refresh ─────────────────────────────────────────────────────────────

async function refresh() {
  const res = await api('state');
  const before = JSON.stringify((_state.providers || []).map(p => [
    p.name, p.base_url, p.auth?.kind, p.auth?.connected,
    (p.models || []).map(m => m.id),
  ]));
  if (res) {
    _state = res;
    const after = JSON.stringify((_state.providers || []).map(p => [
      p.name, p.base_url, p.auth?.kind, p.auth?.connected,
      (p.models || []).map(m => m.id),
    ]));
    if (_currentScreen === 'providers' && before !== after) await renderProviders();
  }
  renderSidebar();
}

async function tickRefresh() {
  await refresh();
  if (_currentScreen === 'home') renderHome();
  else if (_currentScreen === 'target' && _currentTarget) renderTarget(_currentTarget);
}

function startAutoRefresh() {
  _refreshTimer = setInterval(tickRefresh, 3000);
}

// ── Utility ───────────────────────────────────────────────────────────────────

function escHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// ── Wire up static controls ───────────────────────────────────────────────────

function wireControls() {
  // Explicit size controls remain usable even when Windows hides the border of a frameless window.
  const resizeBy = (delta) => {
    const api = window.pywebview?.api;
    if (!api?.resize_window) return;
    const width = Math.max(520, Math.min(1600, Math.round(window.innerWidth + delta)));
    const height = Math.max(500, Math.min(1200, Math.round(window.innerHeight + delta)));
    api.resize_window(width, height).catch(() => toast('Não foi possível redimensionar a janela.', 'error'));
  };
  document.getElementById('btn-smaller')?.addEventListener('click', () => resizeBy(-80));
  const toggleMaximize = async () => {
    const api = window.pywebview?.api;
    if (!api?.maximize_window) { resizeBy(80); return; }
    const res = await api.maximize_window();
    if (!res || !res.ok) resizeBy(80);
  };
  document.getElementById('btn-larger')?.addEventListener('click', toggleMaximize);
  // Duplo clique na barra de título maximiza/restaura, como nos apps nativos.
  document.querySelector('.ab-titlebar')?.addEventListener('dblclick', (event) => {
    if (event.target.closest('button')) return;
    toggleMaximize();
  });

  // Frameless windows do not expose a native resize border; use this corner grip.
  const resizeGrip = document.getElementById('ab-resize-grip');
  if (resizeGrip) {
    let drag = null;
    let resizeTimer = null;
    let lastSize = '';
    const sendSize = (width, height) => {
      const size = `${width}x${height}`;
      if (size === lastSize || !window.pywebview?.api?.resize_window) return;
      lastSize = size;
      window.pywebview.api.resize_window(width, height).catch(() => { lastSize = ''; });
    };
    resizeGrip.addEventListener('pointerdown', (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      drag = { x: event.screenX, y: event.screenY, width: window.innerWidth, height: window.innerHeight };
      resizeGrip.setPointerCapture(event.pointerId);
    });
    resizeGrip.addEventListener('pointermove', (event) => {
      if (!drag) return;
      event.preventDefault();
      const width = Math.max(520, Math.round(drag.width + event.screenX - drag.x));
      const height = Math.max(500, Math.round(drag.height + event.screenY - drag.y));
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => sendSize(width, height), 80);
    });
    const stopResize = (event) => {
      if (!drag) return;
      const width = Math.max(520, Math.round(drag.width + event.screenX - drag.x));
      const height = Math.max(500, Math.round(drag.height + event.screenY - drag.y));
      clearTimeout(resizeTimer);
      drag = null;
      sendSize(width, height);
    };
    resizeGrip.addEventListener('pointerup', stopResize);
    resizeGrip.addEventListener('pointercancel', stopResize);
  }

  // Window controls
  // Redimensionamento pelas bordas/cantos, como um app nativo do Windows.
  let edgeDrag = null;
  const EDGE_MIN_W = 560;
  const EDGE_MIN_H = 480;
  document.querySelectorAll('[data-resize]').forEach((zone) => {
    zone.addEventListener('pointerdown', async (event) => {
      if (event.button !== 0) return;
      const api = window.pywebview?.api;
      if (!api?.get_window_geometry || !api?.set_window_geometry) return;
      event.preventDefault();
      const geo = await api.get_window_geometry();
      if (!geo || !geo.ok) return;
      const dir = zone.dataset.resize;
      edgeDrag = {
        dir, startX: event.screenX, startY: event.screenY,
        x: geo.x, y: geo.y, width: geo.width, height: geo.height,
      };
      zone.setPointerCapture(event.pointerId);
      const onMove = (moveEvent) => {
        if (!edgeDrag) return;
        const dx = moveEvent.screenX - edgeDrag.startX;
        const dy = moveEvent.screenY - edgeDrag.startY;
        let { x, y, width, height } = edgeDrag;
        if (dir.includes('e')) width += dx;
        if (dir.includes('s')) height += dy;
        if (dir.includes('w')) { width -= dx; x += dx; }
        if (dir.includes('n')) { height -= dy; y += dy; }
        if (width < EDGE_MIN_W) { if (dir.includes('w')) x -= (EDGE_MIN_W - width); width = EDGE_MIN_W; }
        if (height < EDGE_MIN_H) { if (dir.includes('n')) y -= (EDGE_MIN_H - height); height = EDGE_MIN_H; }
        api.set_window_geometry(Math.round(x), Math.round(y), Math.round(width), Math.round(height));
      };
      const onUp = () => {
        edgeDrag = null;
        zone.removeEventListener('pointermove', onMove);
        zone.removeEventListener('pointerup', onUp);
        zone.removeEventListener('pointercancel', onUp);
      };
      zone.addEventListener('pointermove', onMove);
      zone.addEventListener('pointerup', onUp);
      zone.addEventListener('pointercancel', onUp);
    });
  });

  document.getElementById('btn-minimize')?.addEventListener('click', () => {
    window.pywebview?.api?.minimize();
  });

  // Hide to the system tray; the tray icon keeps "Mostrar" and "Sair".
  document.getElementById('btn-tray')?.addEventListener('click', () => {
    const api = window.pywebview?.api;
    if (api?.hide_window) api.hide_window();
    else toast('Bandeja do sistema indisponível.', 'error');
  });
  document.getElementById('btn-close')?.addEventListener('click', () => {
    const api = window.pywebview?.api;
    if (api?.request_close) api.request_close();
    else if (api?.quit) api.quit();
  });

  // Marca da sidebar volta para o início (não havia caminho de volta).
  document.getElementById('btn-home')?.addEventListener('click', () => go('home'));

  // Home: providers button
  document.getElementById('btn-providers')?.addEventListener('click', () => go('providers'));

  // Target back
  document.getElementById('btn-back-target')?.addEventListener('click', () => go('home'));

  // Providers back + add
  document.getElementById('btn-back-providers')?.addEventListener('click', () => go('home'));
  document.getElementById('btn-add-sidebar')?.addEventListener('click', () => go('add'));
  document.getElementById('btn-settings')?.addEventListener('click', () => go('settings'));
  document.getElementById('btn-monitor')?.addEventListener('click', () => go('monitor'));
  document.getElementById('btn-logs')?.addEventListener('click', () => go('logs'));
  document.getElementById('btn-agents')?.addEventListener('click', () => go('agents'));
  document.getElementById('btn-jobs')?.addEventListener('click', () => { go('jobs'); populateRunAgents(); populateWorkspaces(); });
  document.getElementById('btn-reviews')?.addEventListener('click', () => { go('reviews'); populateWorkspaces(); });
  document.getElementById('btn-save-workspace')?.addEventListener('click', () => saveWorkspace());
  document.getElementById('btn-workflows')?.addEventListener('click', () => go('workflows'));
  document.getElementById('btn-mcp')?.addEventListener('click', () => go('mcp'));
  document.getElementById('btn-refresh-mcp')?.addEventListener('click', () => renderMcp());
  document.getElementById('btn-plan-workflow')?.addEventListener('click', () => planWorkflow());
  document.getElementById('btn-analyze-review')?.addEventListener('click', () => analyzeReview());
  document.getElementById('btn-consensus')?.addEventListener('click', () => synthesizeConsensus());
  document.getElementById('btn-refresh-jobs')?.addEventListener('click', () => renderJobs());
  document.getElementById('btn-preview-run')?.addEventListener('click', () => renderRunPreview());

  document.getElementById('btn-create-policy')?.addEventListener('click', () => {
    createPolicyFromForm();
  });
  document.getElementById('btn-execute-run')?.addEventListener('click', () => submitRun());
  document.getElementById('run-approve')?.addEventListener('change', (event) => {
    const execute = document.getElementById('btn-execute-run');
    if (execute) execute.disabled = !event.target.checked;
  });
  document.getElementById('btn-refresh-agents')?.addEventListener('click', () => renderAgents(true));
  document.getElementById('btn-retry-agents')?.addEventListener('click', () => renderAgents(true));
  document.getElementById('btn-refresh-logs')?.addEventListener('click', () => renderLogs());
  document.getElementById('btn-refresh-monitor')?.addEventListener('click', () => renderMonitor());
  document.getElementById('btn-add-from-providers')?.addEventListener('click', () => go('add'));

  const bindSetting = (id, key) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener('change', async () => {
      const res = await api('set_setting', key, el.checked);
      if (!res || !res.ok) {
        el.checked = !el.checked;
        toast(res?.error || 'Não foi possível salvar a preferência.', 'error');
        return;
      }
      toast('Preferência salva.', 'success');
      renderSettings();
    });
  };
  bindSetting('set-start-with-windows', 'start_with_windows');
  bindSetting('set-close-to-tray', 'close_to_tray');

  // Atalho para a extensão Cookie Editor (Chrome Web Store)
  document.getElementById('btn-cookie-editor')?.addEventListener('click', async () => {
    const url = 'https://chromewebstore.google.com/detail/cookie-editor/ookdjilphngeeeghgngjabigmpepanpl';
    const res = await api('open_external', url);
    if (!res || !res.ok) toast(res?.error || 'Não foi possível abrir o navegador.', 'error');
  });

  // Wizard: trocar provedor (volta ao passo 1) e prévia dos modelos
  document.getElementById('btn-change-provider')?.addEventListener('click', () => showAddStep(1));
  document.getElementById('f-models')?.addEventListener('input', renderModelPreview);
  document.getElementById('model-picker')?.addEventListener('change', renderModelPreview);

  // Add/Edit back + cancel
  document.getElementById('btn-back-add')?.addEventListener('click', () =>
    (_addStep === 2 && !_editingProvider) ? showAddStep(1) : go('providers'));
  document.getElementById('btn-cancel')?.addEventListener('click', () =>
    go('providers'));

  // One-click mode switch. The backend performs a graceful restart when the
  // desktop client must reload its configuration; no second confirmation dialog.
  let _modeSwitchPending = false;
  async function activateClientMode(mode) {
    if (!_currentTarget || _modeSwitchPending) return;
    if (mode === 'bridge' && (!_state.providers || !_state.providers.length)) {
      toast('Adicione e salve um provedor antes de usar o AI Bridge.', 'error');
      return;
    }
    _modeSwitchPending = true;
    const bridgeButton = document.getElementById('pill-bridge');
    const originalButton = document.getElementById('pill-original');
    if (bridgeButton) bridgeButton.disabled = true;
    if (originalButton) originalButton.disabled = true;
    try {
      const res = await api('activate_target', _currentTarget, mode);
      if (res?.ok) {
        toast(res.message || (mode === 'bridge' ? 'Modo AI Bridge aplicado.' : 'Modo original restaurado.'), 'success');
        await refresh();
        renderTarget(_currentTarget);
      } else {
        toast(res?.error || 'Não foi possível alternar o modo.', 'error');
        await refresh();
        renderTarget(_currentTarget);
      }
    } catch (error) {
      toast('Falha ao alternar o modo: ' + (error?.message || error), 'error');
      await refresh();
      renderTarget(_currentTarget);
    } finally {
      _modeSwitchPending = false;
      if (bridgeButton) bridgeButton.disabled = false;
      if (originalButton) originalButton.disabled = false;
    }
  }

  document.getElementById('pill-bridge')?.addEventListener('click', () => activateClientMode('bridge'));
  document.getElementById('pill-original')?.addEventListener('click', () => activateClientMode('original'));
  document.getElementById('target-model-select')?.addEventListener('change', async (event) => {
    const result = await api('set_active_model', event.target.value);
    if (result?.ok) {
      await refresh();
      renderTarget(_currentTarget);
      toast('Modelo padrão atualizado. Novas sessões do Codex usarão este modelo.', 'success');
    } else {
      toast(result?.error || 'Não foi possível alterar o modelo padrão.', 'error');
    }
  });

  // Go to providers from target screen
  document.getElementById('btn-go-providers-from-target')?.addEventListener('click', () => go('providers'));

  // Auth mode (API key vs OAuth)
  document.getElementById('f-auth-kind')?.addEventListener('change', (e) => {
    syncAuthUi({ kind: e.target.value, source: document.getElementById('f-oauth-source')?.value });
  });

  // Start the bridge's own OAuth login (saves the provider first when it is new)
  document.getElementById('btn-oauth-login')?.addEventListener('click', async () => {
    const name = document.getElementById('f-name')?.value?.trim();
    const source = document.getElementById('f-oauth-source')?.value || 'codex';
    if (!name) { toast('Informe o nome do provedor antes de entrar.', 'error'); return; }
    let providerName = _editingProvider;
    if (!providerName) {
      const url = document.getElementById('f-url')?.value?.trim() || '';
      const models = document.getElementById('f-models')?.value?.trim() || '';
      const protocol = document.getElementById('f-protocol')?.value || '';
      const saved = await api('add_provider', name, url, '', models, { kind: 'oauth', source }, protocol || null);
      if (!saved || !saved.ok) { toast(saved?.error || 'Salve o provedor antes de entrar.', 'error'); return; }
      providerName = name;
    }
    const res = await api('get_oauth_login_url', providerName);
    const statusEl = document.getElementById('oauth-status');
    if (res && res.ok) {
      if (statusEl) statusEl.textContent = 'Login aberto no navegador — conclua para liberar o provedor.';
      toast('Login aberto no navegador.', 'success');
      pollOauth(providerName);
    } else {
      toast(res?.error || 'Não foi possível iniciar o login OAuth.', 'error');
    }
  });

  // Show/hide API key
  document.getElementById('btn-show-key')?.addEventListener('click', () => {
    const input = document.getElementById('f-key');
    if (!input) return;
    const isHidden = input.type === 'password';
    input.type = isHidden ? 'text' : 'password';
    document.getElementById('icon-eye')?.classList.toggle('hidden', isHidden);
    document.getElementById('icon-eye-off')?.classList.toggle('hidden', !isHidden);
  });

  // Buscar modelos direto na API do provedor
  document.getElementById('btn-fetch-models')?.addEventListener('click', async () => {
    const btn = document.getElementById('btn-fetch-models');
    const status = document.getElementById('models-status');
    const name = document.getElementById('f-name')?.value?.trim() || '';
    const url = document.getElementById('f-url')?.value?.trim() || '';
    const key = document.getElementById('f-key')?.value?.trim() || '';
    const envKey = document.getElementById('f-env-key')?.value?.trim() || '';
    const auth = currentAuth();
    if (!url && !_editingProvider) { toast('Informe a URL base para buscar os modelos.', 'error'); return; }
    if (btn) { btn.disabled = true; btn.textContent = 'Buscando…'; }
    const res = await api('fetch_models', _editingProvider || name, url, key, envKey, auth);
    if (btn) { btn.disabled = false; btn.textContent = 'Buscar modelos disponíveis'; }
    if (!res || !res.ok) {
      if (status) status.textContent = res?.error || '';
      toast(res?.error || 'Falha ao buscar modelos.', 'error');
      return;
    }
    _discoveredModels = res.models || [];
    if (status) status.textContent = `${res.total} modelos · ${res.free_count} gratuitos`;
    renderModelPicker();
  });

  document.getElementById('only-free')?.addEventListener('change', renderModelPicker);
  document.getElementById('btn-select-all')?.addEventListener('click', () => {
    document.querySelectorAll('#model-picker input[data-model]').forEach(box => { box.checked = true; });
  });
  document.getElementById('btn-clear-models')?.addEventListener('click', () => {
    document.querySelectorAll('#model-picker input[data-model]').forEach(box => { box.checked = false; });
  });

  // Importar provedores/modelos do perfil do DeepSeek Harness
  document.getElementById('btn-import-dsh')?.addEventListener('click', async () => {
    const btn = document.getElementById('btn-import-dsh');
    if (btn) btn.disabled = true;
    const res = await api('import_dsh_providers');
    if (btn) btn.disabled = false;
    if (res && res.ok) {
      const names = res.imported || [];
      if (names.length) {
        toast(`${names.length} provedor(es) importado(s) do DeepSeek Harness: ${names.join(', ')}.`, 'success');
        await refresh();
        go('providers');
      } else {
        const why = (res.skipped || []).map(s => `${s.name} (${s.reason})`).join(', ');
        toast(why ? `Nada novo para importar — ${why}.` : 'Nenhum provedor novo no DSH.', 'info');
      }
    } else {
      toast(res?.error || 'Falha ao importar do DeepSeek Harness.', 'error');
    }
  });

  // Test connection
  document.getElementById('btn-test')?.addEventListener('click', async () => {
    const url = document.getElementById('f-url')?.value?.trim();
    const key = document.getElementById('f-key')?.value?.trim();
    const auth = currentAuth();
    const btn = document.getElementById('btn-test');
    const resultEl = document.getElementById('test-result');
    const importBtn = document.getElementById('btn-import-models');
    if (!auth && !url) { toast('Preencha a URL antes de testar.', 'error'); return; }
    if (!auth && !key && !_editingProvider) { toast('Preencha a chave antes de testar.', 'error'); return; }
    if (auth && !_editingProvider) { toast('Salve o provedor OAuth antes de testar.', 'error'); return; }
    if (btn) { btn.textContent = 'Testando…'; btn.disabled = true; }
    if (importBtn) importBtn.hidden = true;
    const res = await api('test_provider', url || '', key || '', _editingProvider || null);
    if (btn) { btn.textContent = 'Testar conexão'; btn.disabled = false; }
    if (resultEl) {
      resultEl.hidden = false;
      if (res && res.ok) {
        resultEl.className = 'ab-test-ok';
        resultEl.textContent = res.oauth
          ? `✓ ${res.message || 'Sessão OAuth válida'} (${res.protocol})`
          : `✓ Conexão OK — ${res.models_count ?? (res.models || []).length} modelo(s)`;
        if (importBtn && (res.models || []).length) {
          importBtn.hidden = false;
          importBtn.onclick = () => {
            const modelsField = document.getElementById('f-models');
            const current = new Set((modelsField?.value || '').split(/\\r?\\n/).map(x => x.trim()).filter(Boolean));
            (res.models || []).forEach(id => current.add(id));
            if (modelsField) modelsField.value = Array.from(current).join('\\n');
            importBtn.hidden = true;
            toast(`${(res.models || []).length} modelos importados. Revise a lista antes de salvar.`, 'success');
          };
        }
      } else {
        resultEl.className = 'ab-test-error';
        resultEl.textContent = `✗ ${res?.error || 'Falha na conexão'}`;
      }
    }
  });

  // Save provider form
  document.getElementById('add-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = document.getElementById('f-name')?.value?.trim();
    const url = document.getElementById('f-url')?.value?.trim();
    const key = document.getElementById('f-key')?.value?.trim();
    const typedModels = document.getElementById('f-models')?.value?.trim() || '';
    const models = selectedModelLines() || typedModels;
    const auth = currentAuth();
    const cookie = document.getElementById('f-cookie')?.value?.trim() || '';

    if (!name) return;
    if (!auth && !url) { toast('Preencha a URL do provedor.', 'error'); return; }
    if (!auth && !key && !_editingProvider) { toast('Preencha a chave API.', 'error'); return; }
    if (auth && auth.kind === 'cookie') {
      if (!url) { toast('Informe a URL base que aceita o cookie.', 'error'); return; }
      if (!cookie && !_editingProvider) { toast('Cole o cookie de sessão.', 'error'); return; }
    }

    const saveBtn = document.getElementById('btn-save');
    if (saveBtn) saveBtn.disabled = true;

    const protocol = document.getElementById('f-protocol')?.value || '';
    const envKey = document.getElementById('f-env-key')?.value?.trim();
    const res = await api('add_provider', name, url || '', key || '', models, auth, protocol || null, envKey || null, cookie || null);

    if (saveBtn) saveBtn.disabled = false;

    if (res && res.ok) {
      const restartTargets = res.restart_required_targets || [];
      const suffix = auth && auth.kind === 'oauth'
        ? ' OAuth configurado — use “Entrar com…” se ainda não houver sessão.'
        : (auth && auth.kind === 'cookie' ? ' Cookie salvo no keyring (fora do config).' : '');
      if (restartTargets.length) {
        toast(`Provedor "${name}" salvo.${suffix} Reinicie ${restartTargets.join(' e ')} para atualizar o seletor de modelos.`, 'success');
      } else {
        toast(`Provedor "${name}" salvo.${suffix}`, 'success');
      }
      await refresh();
      go('providers');
    } else {
      toast(res?.error || 'Erro ao salvar.', 'error');
    }
  });
}

// ── Boot ──────────────────────────────────────────────────────────────────────

let _booted = false;
// Durante o boot o refresh inicial pode demorar (estado + sessões). Se o usuário
// clicar em outra tela nesse intervalo, o `go('home')` do fim do boot o jogava de
// volta — o clique parecia não ter funcionado.
let _bootInFlight = false;
let _navDuringBoot = false;

async function boot() {
  if (_booted) return;
  _booted = true;
  if (window.__BRIDGE_BROWSER__) {
    // Sem moldura própria: esconde minimizar/bandeja/fechar/redimensionar.
    document.documentElement.classList.add('ab-browser');
  }
  wireControls();
  wireAuthCard();
  wireResultsCard();
  _bootInFlight = true;
  try {
    await refresh();
  } finally {
    _bootInFlight = false;
  }
  if (!_navDuringBoot) go('home');
  startAutoRefresh();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => {
    // pywebview fires window.addEventListener('pywebviewready') when the API is ready
    window.addEventListener('pywebviewready', boot, { once: true });
    // Fallback for dev: if pywebview not present, boot after 300ms
    setTimeout(() => {
      if (!window.pywebview || window.__BRIDGE_BROWSER__) boot();
    }, 300);
  });
} else {
  window.addEventListener('pywebviewready', boot, { once: true });
  setTimeout(() => { if (!window.pywebview || window.__BRIDGE_BROWSER__) boot(); }, 300);
}


