"""Desktop contract tests for the Agentes screen (static + bridge wiring).

The screen is validated two ways:
* the HTML/JS contract (ids, accessibility attributes, error branch, no fake
  states) is asserted against the real files;
* the pywebview method ``get_agents`` is exercised through the Bridge object.

No agent task is ever executed by these tests.
"""
import re
from pathlib import Path

import pytest

from ai_bridge import agent_registry
from ai_bridge.bridge import Bridge

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'ai_bridge' / 'ui'
HTML = (UI / 'index.html').read_text(encoding='utf-8')
JS = (UI / 'app.js').read_text(encoding='utf-8')


def _render_agents_body() -> str:
    match = re.search(r'async function renderAgents\(.*?\n\}\n', JS, re.S)
    assert match, 'renderAgents() not found in app.js'
    return match.group(0)


def test_agents_screen_exists_and_is_reachable_by_keyboard():
    assert 'data-screen="agents"' in HTML
    # A <button> is focusable and activates with Enter/Space without extra JS.
    assert re.search(r'<button id="btn-agents"[^>]*>', HTML)
    assert 'id="agents-list"' in HTML


def test_agents_screen_declares_accessibility_attributes():
    assert re.search(r'id="agents-list"[^>]*aria-live="polite"', HTML)
    assert re.search(r'id="agents-error"[^>]*role="alert"', HTML)
    assert 'id="btn-retry-agents"' in HTML
    assert 'aria-current' in JS  # active nav item is announced


def test_loading_state_is_finite_and_errors_replace_it():
    body = _render_agents_body()
    # Explicit loading text, published through aria-busy...
    assert 'aria-busy' in body
    assert 'Lendo agentes instalados' in body
    # ...never an infinite loop or timer-driven spinner.
    assert 'setInterval' not in body
    assert 'while (true)' not in body
    # Failure path must surface the error, not hang.
    assert 'agents-error' in body
    assert "res.ok !== true" in body


def test_installed_authenticated_connected_tested_are_not_collapsed():
    body = _render_agents_body()
    # The four dimensions are rendered by an explicit helper, never a single label.
    assert 'function agentClaims(' in JS
    assert 'agentClaims(agent)' in body
    assert 'autenticação:' in JS
    assert 'conectado:' in JS
    assert 'não testado' in JS
    # Distinct badges per discovery state instead of one generic "ok".
    for label in ('instalado', 'indisponível', 'não instalado',
                  'wrapper bloqueado', 'plataforma não suportada'):
        assert label in JS, f'missing state badge: {label}'


def test_execution_is_visibly_disabled_in_the_card():
    body = _render_agents_body()
    # O texto fixo "execução desativada" saiu: agora segue a política real.
    assert 'policyHint' in body
    assert 'execução liberada' in body


def test_agents_view_renders_only_whitelisted_fields():
    body = _render_agents_body()
    assert "api('get_agents'" in body
    # Card body uses path/state explicitly; version and claims come from helpers.
    for field in ('agent.path', 'agent.state'):
        assert field in body, f'expected explicit field use: {field}'
    assert 'agentVersionLabel(agent)' in body
    assert 'agentClaims(agent)' in body
    assert 'agent.version' in JS          # used by agentVersionLabel
    for field in ('agent.auth', 'agent.connected', 'agent.tested'):
        assert field in JS, f'expected explicit field use: {field}'
    # Sem despejo de objeto na tela: o payload inteiro nunca vai para innerHTML.
    # `JSON.stringify` é legítimo no corpo do fetch (transporte do modo navegador).
    assert 'innerHTML = JSON.stringify' not in JS
    assert 'JSON.stringify(agent' not in JS
    assert 'JSON.stringify(payload' not in JS
    assert 'JSON.stringify' not in body


def test_version_diagnostic_is_shown_on_its_own_line():
    """A CLI that answers with an error message must not hide it."""
    body = _render_agents_body()
    assert 'ab-agent-note' in body
    assert 'version_detail' in body
    assert 'ab-agent-claims' in body


def test_navigation_wires_the_agents_screen():
    assert "document.getElementById('btn-agents')?.addEventListener('click', () => go('agents'))" in JS
    assert "else if (screen === 'agents') renderAgents();" in JS
    assert "document.getElementById('btn-refresh-agents')?.addEventListener('click', () => renderAgents(true))" in JS


def test_bridge_exposes_get_agents_contract(monkeypatch):
    payload = {'ok': True, 'schema': agent_registry.SCHEMA, 'agents': [],
               'counts': {'total': 0, 'discovered': 0, 'unavailable': 0, 'executable': 0},
               'execution_enabled': False, 'cached': False}
    seen = {}

    def fake_discover(*, force=False):
        seen['force'] = force
        return payload

    monkeypatch.setattr(agent_registry, 'discover', fake_discover)
    # O bridge anota a política (executable_now / executable_agents) por cima do
    # payload da descoberta: comparar o núcleo, não a igualdade exata.
    result = Bridge().get_agents()
    for key in ('ok', 'schema', 'counts', 'agents'):
        assert result[key] == payload[key], key
    assert result['counts']['executable'] == 0
    assert seen['force'] is False
    forced = Bridge().get_agents(force=True)
    for key in ('ok', 'schema', 'counts', 'agents'):
        assert forced[key] == payload[key], key
    assert seen['force'] is True


def test_bridge_reports_discovery_failure_instead_of_raising(monkeypatch):
    def boom(*, force=False):
        raise RuntimeError('registry unavailable')

    monkeypatch.setattr(agent_registry, 'discover', boom)
    result = Bridge().get_agents()
    assert result['ok'] is False
    assert 'registry unavailable' in result['error']
    assert result['schema'] == agent_registry.SCHEMA


@pytest.mark.parametrize('forbidden', ['sk-', 'Bearer ', 'api_key', 'password'])
def test_agents_ui_source_carries_no_secret_material(forbidden):
    body = _render_agents_body()
    assert forbidden.lower() not in body.lower()


def test_every_agent_field_interpolation_is_escaped():
    """Untrusted agent text (path, version, reason) must never reach innerHTML raw."""
    body = _render_agents_body()
    interpolations = re.findall(r'\$\{([^}]*)\}', body)
    data_interpolations = [expr.strip() for expr in interpolations if 'agent.' in expr]
    assert data_interpolations, 'expected the card to interpolate agent fields'
    for expr in data_interpolations:
        assert expr.startswith('escHtml('), f'unescaped interpolation: {expr}'


def test_card_shows_how_the_agent_would_be_launched():
    """`via node` (shim resolvido) e `nativo` são visíveis, não inferidos."""
    body = _render_agents_body()
    assert "agent.launch" in body
    assert "via node" in body
    assert 'nativo' in body
