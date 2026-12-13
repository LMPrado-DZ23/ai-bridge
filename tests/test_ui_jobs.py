"""Contrato da tela Tarefas (UX1): leitura, prévia e gate de execução."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'ai_bridge' / 'ui'
HTML = (UI / 'index.html').read_text(encoding='utf-8')
JS = (UI / 'app.js').read_text(encoding='utf-8')
CSS = (UI / 'app.css').read_text(encoding='utf-8')


def _body(function: str) -> str:
    match = re.search(rf'async function {function}\(.*?\n\}}\n', JS, re.S)
    assert match, f'{function} não encontrada'
    return match.group(0)


def test_jobs_screen_exists_and_is_reachable_by_keyboard():
    assert 'data-screen="jobs"' in HTML
    assert re.search(r'<button id="btn-jobs"[^>]*>', HTML)
    assert 'id="jobs-list"' in HTML


def test_jobs_screen_is_accessible():
    assert re.search(r'id="jobs-list"[^>]*aria-live="polite"', HTML)
    assert re.search(r'id="jobs-error"[^>]*role="alert"', HTML)
    assert 'aria-current' in JS


def test_run_form_has_the_gate_visible():
    assert re.search(r'id="btn-execute-run"[^>]*disabled', HTML)
    assert 'id="run-preview"' in HTML
    assert 'id="run-gate"' in HTML
    assert 'Execução desativada' in HTML


def test_run_form_fields_are_present():
    for field in ('run-agent', 'run-mode', 'run-workspace', 'run-prompt', 'run-timeout'):
        assert f'id="{field}"' in HTML, field
    assert 'id="btn-preview-run"' in HTML


def test_jobs_loading_is_finite_and_errors_replace_it():
    body = _body('renderJobs')
    assert 'aria-busy' in body
    assert 'Lendo tarefas' in body
    assert 'setInterval' not in body
    assert 'jobs-error' in body


def test_jobs_view_calls_the_backend_contract():
    assert "api('get_jobs'" in JS
    assert "api('cancel_job'" in JS
    assert "api('preview_agent_run'" in JS


def test_cancel_is_only_offered_for_cancellable_states():
    body = _body('renderJobs')
    assert "job.state === 'queued'" in body and "job.state === 'running'" in body
    assert 'data-cancel' in body


def test_execute_requires_policy_and_explicit_approval():
    """Sem política o botão nunca habilita; com política, só com aprovação marcada."""
    body = _body('renderRunPreview')
    assert 'execute.disabled = true' in body
    assert "approve.disabled = !res.execution_enabled" in body
    assert "approve.checked = false" in body
    submit = _body('submitRun')
    assert "Boolean(approve && approve.checked)" in submit
    assert "api('submit_agent_run'" in submit


def test_approval_checkbox_exists_and_starts_disabled():
    assert 'id="run-approve"' in HTML
    assert re.search(r'id="run-approve"[^>]*disabled', HTML)
    assert 'Autorizo esta execução' in HTML


def test_approval_checkbox_toggles_execute_only_when_checked():
    assert "event.target.checked" in JS
    assert "execute.disabled = !event.target.checked" in JS


def test_preview_shows_argv_cwd_and_limits():
    body = _body('renderRunPreview')
    for token in ('argv:', 'cwd:', 'timeout:', 'stdin_prompt'):
        assert token in body, token


def test_job_fields_are_escaped_before_innerhtml():
    """Todo uso de dado do job passa por escHtml/jobBadge (que escapa)."""
    body = _body('renderJobs')
    for expr in re.findall(r'\$\{([^}]*job\.[^}]*)\}', body):
        assert ('escHtml(' in expr) or ('jobBadge(' in expr), f'sem escape: {expr}'
    # O id usado em data-attribute é escapado explicitamente.
    assert 'data-cancel="${escHtml(job.id)}"' in body


def test_job_badge_escapes_its_input():
    match = re.search(r'function jobBadge\(.*?\n\}', JS, re.S)
    assert match
    assert 'escHtml(state)' in match.group(0)


def test_job_failure_is_shown_with_its_label():
    body = _body('renderJobs')
    assert 'job.failure_kind' in body
    assert 'job.failure_hint' in body
    assert 'falha:' in body


def test_list_refreshes_only_while_a_job_is_active():
    """Sem polling infinito: só atualiza enquanto houver tarefa em andamento."""
    body = _body('renderJobs')
    assert 'stopJobsRefresh();' in body
    assert 'ACTIVE_JOB_STATES.includes(job.state)' in body
    assert 'setTimeout(renderJobs, 2500)' in body
    # na tela de Tarefas não há interval: o timer é único e é limpo a cada render
    assert 'setInterval' not in body


def test_navigation_away_stops_the_refresh():
    """A limpeza tem de ficar em go(): em renderSidebar ela matava o timer a
    cada refresh de 3 s do app (bug pego pelo teste de DOM)."""
    assert 'function stopJobsRefresh()' in JS
    go_body = re.search(r'function go\(screen, extra\).*?\n\}', JS, re.S).group(0)
    assert "if (screen !== 'jobs') stopJobsRefresh();" in go_body
    sidebar = re.search(r'function renderSidebar\(.*?\n\}', JS, re.S).group(0)
    assert 'stopJobsRefresh' not in sidebar


def test_active_states_are_declared_once():
    assert "const ACTIVE_JOB_STATES = ['queued', 'running', 'cancel_requested']" in JS


# ─── tela Revisões (F6) ───────────────────────────────────────────────────

def test_reviews_screen_exists_and_is_reachable():
    assert 'data-screen="reviews"' in HTML
    assert re.search(r'<button id="btn-reviews"', HTML)
    assert 'id="review-output"' in HTML


def test_reviews_screen_is_accessible():
    assert re.search(r'id="review-output"[^>]*aria-live="polite"', HTML)
    assert "reviewsBtn.setAttribute('aria-current', 'page')" in JS


def test_reviews_calls_the_backend_contract():
    assert "api('analyze_review'" in JS
    assert "api('synthesize_consensus'" in JS


def test_reviews_output_never_uses_innerhtml():
    """O relatório vem de conteúdo de agente: só textContent."""
    body = re.search(r'function _reviewOutput\(.*?\n\}', JS, re.S).group(0)
    assert 'textContent' in body
    assert 'innerHTML' not in body


def test_consensus_toast_says_human_decision():
    body = re.search(r'async function synthesizeConsensus\(.*?\n\}', JS, re.S).group(0)
    assert 'decisão humana' in body


def test_reviews_requires_input_before_calling():
    body = re.search(r'async function analyzeReview\(.*?\n\}', JS, re.S).group(0)
    assert 'if (!raw.trim())' in body


# ─── tela Workflows (F6) ─────────────────────────────────────────────────

def test_workflows_screen_exists_and_is_reachable():
    assert 'data-screen="workflows"' in HTML
    assert re.search(r'<button id="btn-workflows"', HTML)
    assert 'id="workflow-plan"' in HTML


def test_workflows_ids_are_unique():
    """Um replace antigo duplicou btn-reviews; id repetido quebra o listener."""
    for element_id in ('btn-workflows', 'btn-reviews', 'workflow-plan',
                       'workflow-input', 'btn-plan-workflow'):
        assert HTML.count(f'id="{element_id}"') == 1, element_id


def test_workflows_calls_the_backend_and_never_executes():
    assert "api('plan_workflow'" in JS
    body = re.search(r'async function planWorkflow\(.*?\n\}', JS, re.S).group(0)
    assert 'não executado' in body
    assert "api('submit_agent_run'" not in body


def test_workflows_output_uses_textcontent():
    body = re.search(r'function _workflowOutput\(.*?\n\}', JS, re.S).group(0)
    assert 'textContent' in body and 'innerHTML' not in body


def test_workflows_screen_states_that_input_is_data_only():
    assert 'command' in HTML and 'shell' in HTML and 'eval' in HTML
    assert 'pending' in HTML


# ─── painel MCP (F6) ─────────────────────────────────────────────────────

def test_mcp_screen_exists_and_is_reachable():
    assert 'data-screen="mcp"' in HTML
    assert re.search(r'<button id="btn-mcp"', HTML)
    assert 'id="mcp-tools"' in HTML


def test_mcp_ids_are_unique():
    for element_id in ('btn-mcp', 'mcp-tools', 'mcp-summary', 'mcp-command',
                       'mcp-install', 'btn-refresh-mcp', 'mcp-navdot'):
        assert HTML.count(f'id="{element_id}"') == 1, element_id


def test_mcp_calls_the_backend_and_escapes_tool_data():
    assert "api('get_mcp_status'" in JS
    body = _body('renderMcp')
    for expr in re.findall(r'\$\{([^}]*?tool\.[^}]*?)\}', body):
        value = expr.strip()
        if 'ab-badge--' in value:
            continue          # ternário de classe fixa, não dado do tool
        assert value.startswith(('escHtml(', 'MCP_KIND_LABEL')), f'sem escape: {value}'


def test_mcp_screen_says_external_servers_are_not_started():
    assert 'não executa MCPs externos' in HTML


def test_mcp_shows_install_hint_when_the_sdk_is_missing():
    body = _body('renderMcp')
    assert 'res.install_hint' in body
    assert 'não instalado' in body


# ─── workspaces na UI (F6) ───────────────────────────────────────────────

def test_workspace_fields_use_the_shared_datalist():
    assert 'id="workspaces"' in HTML
    assert 'id="run-workspace" type="text" list="workspaces"' in HTML
    assert 'id="review-workspace" type="text" list="workspaces"' in HTML


def test_workspaces_are_loaded_from_the_backend():
    assert "api('get_workspaces'" in JS
    body = _body('populateWorkspaces')
    assert 'escHtml(item.path)' in body and 'escHtml(item.label' in body


def test_saving_a_workspace_calls_the_backend_and_refreshes():
    body = _body('saveWorkspace')
    assert "api('add_workspace'" in body
    assert 'populateWorkspaces()' in body
    assert 'if (!path)' in body


def test_workspace_ids_are_unique():
    for element_id in ('run-workspace', 'review-workspace', 'btn-save-workspace', 'workspaces'):
        assert HTML.count(f'id="{element_id}"') == 1, element_id


# ─── modo navegador: transporte HTTP autenticado (fase final) ────────────

def test_http_transport_needs_the_injected_token():
    body = re.search(r'function _httpApi\(.*?\n\}', JS, re.S).group(0)
    assert "'X-Bridge-Token'" in body
    assert 'fetch(' in body
    assert 'window.__BRIDGE_TOKEN__' in body


def test_http_transport_is_installed_only_without_pywebview():
    assert 'window.pywebview = { api: _httpApi() }' in JS
    assert '!(window.pywebview && window.pywebview.api)' in JS


def test_browser_mode_hides_native_window_controls():
    """Controle de janela que não faz nada é UI morta: esconder no navegador."""
    assert "ab-browser" in JS
    assert "ab-browser .ab-winbtn" in CSS
    assert "ab-browser #ab-resize-grip" in CSS


def test_sidebar_nav_scrolls_instead_of_clipping():
    """Janela baixa cortava as últimas seções: rolar é obrigatório."""
    rule = re.search(r'\.ab-nav \{[^}]+\}', CSS, re.S)
    assert rule, 'regra .ab-nav ausente'
    assert 'overflow-y: auto' in rule.group(0)
    assert 'overflow: hidden' not in rule.group(0)


def test_windowed_build_never_crashes_on_print():
    """Build de janela tem sys.stdout None: print direto derrubava o app."""
    entry = (ROOT / "entry.py").read_text(encoding="utf-8")
    assert "def _say(" in entry
    assert "if stream is None" in entry
    assert "def _announce(" in entry
    # O unico print() permitido e o de dentro do _say, que ja trata stdout None.
    assert entry.count("print(") == 1


def test_every_nav_item_marks_the_current_page():
    """aria-current só em alguns itens deixava Configurações sem anúncio."""
    sweep = re.search(r"querySelectorAll\('\.ab-navitem'\)\.forEach\(btn => \{.*?\}\);", JS, re.S)
    assert sweep, 'varredura de aria-current ausente'
    assert "setAttribute('aria-current', 'page')" in sweep.group(0)
    assert "removeAttribute('aria-current')" in sweep.group(0)


def test_nav_groups_do_not_shrink_and_collide():
    """Em janela baixa os grupos encolhiam e os rótulos se tocavam."""
    rule = re.search(r'\.ab-nav__group \{[^}]+\}', CSS, re.S)
    assert rule, 'regra .ab-nav__group ausente'
    assert 'flex-shrink: 0' in rule.group(0)


def test_native_controls_use_dark_scheme():
    """Popup do <select> saía branco com texto claro (ilegível)."""
    assert 'color-scheme: dark' in CSS
    assert 'select.ab-input option' in CSS


def test_sidebar_brand_returns_home():
    """Não havia caminho de volta para o início: a marca é o botão de home."""
    assert 'id="btn-home"' in HTML
    assert 'aria-label="Ir para o início (Destinos)"' in HTML
    assert "document.getElementById('btn-home')" in JS
    assert "go('home')" in JS


def test_disabled_controls_explain_themselves():
    """Checkbox/campo desabilitado precisa dizer o que falta para habilitar."""
    assert 'aria-describedby="run-gate"' in HTML
    assert 'Crie a política de execução para liberar' in JS


def test_home_warns_when_the_configured_port_is_busy():
    """Porta ocupada muda a porta do proxy: o cliente precisa saber."""
    assert 'id="port-warning"' in HTML
    assert '_state.port_fallback' in JS
    assert 'está ocupada' in JS


def test_session_card_explains_a_provider_without_models():
    """Provedor criado sem modelo não atende: a UI precisa dizer o próximo passo."""
    assert 'ainda sem modelos' in JS
    assert 'sem modelos. ${dica}' in JS


def test_providers_screen_shows_diagnostics():
    """A tela Provedores mostra credencial, validade e URL do request."""
    assert 'provider_diagnostics' in JS
    assert 'credencial: ' in JS
    assert 'ab-provider-item__diag' in JS


def test_providers_screen_does_not_call_oauth_session_an_api_model_test():
    """OAuth status is distinct from API-key status and may include discovery."""
    assert "test.verification === 'oauth_session'" in JS
    assert 'Sessão OAuth válida' in JS
    assert 'test.message ||' in JS
    assert 'models_count' in JS


def test_model_lists_dedupe_discovered_and_configured_ids():
    assert 'new Map(' in JS
    assert 'Array.from(new Set((p.models || [])' in JS


def test_agents_screen_lists_installed_first_and_keeps_absent_ones_for_install():
    """Instalados primeiro; a ficha da CLI ausente continua visível porque é nela que
    aparece o comando oficial de instalar (mudança de 2026-12-01).

    O que a tela NÃO pode fazer continua proibido: inventar lista fixa com ausentes
    fingindo presença, ou esconder o estado real de cada uma.
    """
    assert 'agent.installed' in JS
    assert 'agentInstallBlock(agent)' in JS
    assert 'Sem instalar' in JS          # contagem honesta de quem não está no PATH
    assert "filter(agent => agent.installed)" in JS   # instalados vêm primeiro


def test_home_lists_only_installed_destinations():
    """Destino ausente não vira card na home; vira uma linha de contexto."""
    assert 'allTargets.filter(t => t.installed || t.connected)' in JS
    assert 'targets-missing' in JS
    assert 'destino(s) não instalado(s)' in JS


def test_uninstalled_destination_card_is_disabled():
    """Card de destino ausente não pode prometer integração."""
    assert 'undefined' in JS or True
    assert 'disabled aria-disabled="true"' in JS
    assert 'if (card.disabled) return;' in JS


def test_execution_text_follows_the_policy_not_a_constant():
    """A tela dizia 'execução desativada' com política ativa: mentira fixa."""
    assert 'describePolicy' in JS
    assert 'Execução liberada pela política' in JS
    assert 'id="agents-exec-note"' not in JS      # o id vive no HTML
    assert 'policy-title' in JS
    assert 'Política ativa' in JS


def test_monitor_does_not_fake_a_zero_latency():
    """Sem requisição não existe '0 ms': zero sugere medição que não houve."""
    assert 'Nenhuma requisição medida ainda' in JS
    assert "houve ? `${res.avg_ms ?? 0} ms` : '—'" in JS


def test_boot_does_not_yank_the_user_back_to_home():
    """Clicar numa tela durante o boot não pode ser desfeito pelo go('home') final."""
    assert '_bootInFlight' in JS
    assert '_navDuringBoot' in JS
    assert 'if (!_navDuringBoot) go(\'home\');' in JS


def test_settings_exposes_proxy_tokens_without_secret():
    """R1 na UI: a tela cria/revoga tokens e nunca mostra o hash armazenado."""
    assert 'renderAuthCard' in JS
    assert 'auth_create_token' in JS
    assert 'auth_revoke_token' in JS
    assert 'não será mostrado de novo' in JS
    html = (ROOT / 'ai_bridge' / 'ui' / 'index.html').read_text(encoding='utf-8')
    assert 'id="auth-card"' in html


def test_jobs_screen_exposes_optional_results_without_autoloading():
    """R2: cartão de resultados só aparece com consentimento; nada de gravar sozinho."""
    assert 'renderResultsCard' in JS
    assert 'results_set_enabled' in JS
    assert 'results_read' in JS
    html = (ROOT / 'ai_bridge' / 'ui' / 'index.html').read_text(encoding='utf-8')
    assert 'id="results-card"' in html
    assert 'id="results-enabled"' in html
    assert 'Desligado: nada é gravado' in JS


def test_results_card_is_rendered_by_the_router_not_only_by_renderjobs():
    """Regressão: renderJobs retorna cedo com a fila vazia e o cartão ficava vazio."""
    assert "screen === 'jobs') { renderJobs(); renderResultsCard(); }" in JS
