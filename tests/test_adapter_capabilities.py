"""Capacidades verificadas por versão (F2).

O probe lê o `--help` real; nada é habilitado por declaração e flags de bypass
de permissão/sandbox nunca entram como capacidade utilizável.
"""
import pytest

from ai_bridge import agent_registry
from ai_bridge.adapters import capabilities
from ai_bridge.adapters.contract import LaunchPlan

CODEX_HELP = """Codex CLI
Usage: codex [OPTIONS] [PROMPT]
Commands:
  exec              Run Codex non-interactively
  review            Run a code review non-interactively
  doctor            Diagnose local Codex installation
Options:
  --sandbox <MODE>  --model <MODEL>  --cd <DIR>
  --dangerously-bypass-approvals-and-sandbox
"""

CLAUDE_HELP = """Usage: claude [options] [command] [prompt]
Options:
  -p, --print
  --output-format <format>
  --allowedTools <tools...>
  --add-dir <directories...>
  --allow-dangerously-skip-permissions
  --dangerously-skip-permissions
"""


def _run(output, status='ok'):
    return lambda argv, timeout: {'status': status, 'output': output, 'returncode': 0}


def _plan():
    return LaunchPlan(executable='node', extra_args=('cli.js',), via='node-shim', script='cli.js')


# ─── funções puras ──────────────────────────────────────────────────────────

def test_forbidden_flags_are_removed_from_candidates():
    sanitized = capabilities.sanitize_flags(
        ('--model', '--yolo', '--model', '--dangerously-skip-permissions', ''))
    assert sanitized == ('--model',)


def test_observation_without_help_is_unknown_not_true():
    flags = capabilities.observe_flags(None, ('exec', '--model'))
    assert flags == {'exec': None, '--model': None}


def test_observation_marks_only_what_appears_in_help():
    flags = capabilities.observe_flags(CODEX_HELP, ('exec', 'review', '--model', '--json'))
    assert flags == {'exec': True, 'review': True, '--model': True, '--json': False}


def test_forbidden_presence_is_recorded_not_enabled():
    present = capabilities.forbidden_in(CLAUDE_HELP)
    assert '--allow-dangerously-skip-permissions' in present
    assert '--dangerously-skip-permissions' in present
    # Mesmo presentes no help, não viram capacidade.
    flags = capabilities.observe_flags(CLAUDE_HELP, list(capabilities.FORBIDDEN_FLAGS))
    assert flags == {}


def test_digest_is_stable_and_empty_for_no_output():
    assert capabilities.digest('') == ''
    assert capabilities.digest('abc') == capabilities.digest('abc')
    assert len(capabilities.digest('abc')) == 64


# ─── probe ─────────────────────────────────────────────────────────────────

def test_probe_without_a_launch_plan_is_not_launchable():
    result = capabilities.probe(None, ('exec',), run=_run(CODEX_HELP))
    assert result['help']['status'] == 'not_launchable'
    assert result['flags'] == {'exec': None}
    assert result['execution_enabled'] is False


def test_probe_reads_the_real_help_and_reports_flags():
    result = capabilities.probe(_plan(), ('exec', 'doctor', '--json'), run=_run(CODEX_HELP))
    assert result['schema'] == capabilities.SCHEMA
    assert result['help']['status'] == 'ok'
    assert result['help']['bytes'] == len(CODEX_HELP)
    assert len(result['help']['digest']) == 64
    assert result['flags'] == {'exec': True, 'doctor': True, '--json': False}
    assert '--dangerously-bypass-approvals-and-sandbox' in result['forbidden_present']
    assert result['execution_enabled'] is False


def test_probe_timeout_leaves_flags_unknown():
    result = capabilities.probe(_plan(), ('exec',), run=_run('', status='timeout'))
    assert result['help']['status'] == 'timeout'
    assert result['flags'] == {'exec': None}


def test_probe_bounds_the_help_size():
    huge = 'x' * (capabilities.MAX_HELP_BYTES + 5000)
    result = capabilities.probe(_plan(), ('exec',), run=_run(huge + ' exec'))
    assert result['help']['bytes'] <= capabilities.MAX_HELP_BYTES


# ─── integração com o registry ─────────────────────────────────────────────

@pytest.fixture
def fake_discovery(monkeypatch):
    payload = {'ok': True, 'agents': [{
        'id': 'codex', 'state': 'discovered', 'version': 'codex-cli 1.0.0',
        'launch': {'executable': 'node', 'via': 'node-shim', 'script': 'cli.js', 'warnings': []},
    }]}
    monkeypatch.setattr(agent_registry, 'discover', lambda **kwargs: payload)
    return payload


def test_registry_probe_uses_the_launch_plan(fake_discovery):
    result = agent_registry.probe_capabilities('codex', run=_run(CODEX_HELP))
    assert result['ok'] is True
    assert result['agent'] == 'codex'
    assert result['via'] == 'node-shim'
    assert result['version'] == 'codex-cli 1.0.0'
    assert result['flags']['exec'] is True
    assert result['flags']['--sandbox'] is True
    # Só flags declaradas aparecem; nenhuma inventada.
    assert set(result['flags']) <= set(next(s for s in agent_registry.SPECS if s.id == 'codex').capability_flags)
    assert result['execution_enabled'] is False


def test_registry_probe_rejects_unknown_agent():
    result = agent_registry.probe_capabilities('nao-existe')
    assert result['ok'] is False
    assert 'desconhecido' in result['error']


def test_no_spec_declares_a_bypass_flag():
    """Guard-rail: uma edição futura não pode 'declarar' uma flag proibida."""
    for spec in agent_registry.SPECS:
        for flag in spec.capability_flags:
            assert flag.lower() not in capabilities.FORBIDDEN_FLAGS, (spec.id, flag)


def test_registry_probe_reports_modes_derived_from_observed_flags(fake_discovery):
    result = agent_registry.probe_capabilities('codex', run=_run(CODEX_HELP))
    assert result['modes'] == {'review': True, 'delegate': True}


def test_mode_is_unavailable_when_its_flag_was_not_observed(fake_discovery):
    help_without_exec = 'Codex CLI\n  review   Run a code review\n'
    result = agent_registry.probe_capabilities('codex', run=_run(help_without_exec))
    assert result['modes'] == {'review': True, 'delegate': False}


def test_claude_reports_only_delegate(fake_discovery):
    import pytest as _pytest
    from ai_bridge import agent_registry as reg
    payload = {'ok': True, 'agents': [{
        'id': 'claude', 'state': 'discovered', 'version': '2.1.332',
        'launch': {'executable': 'claude.exe', 'via': 'native', 'script': ''}}]}
    with _pytest.MonkeyPatch.context() as mp:
        mp.setattr(reg, 'discover', lambda **kwargs: payload)
        result = reg.probe_capabilities('claude', run=_run(CLAUDE_HELP))
    assert result['modes'] == {'delegate': True}


# ─── cache de capacidades (a prévia da UI não deve rodar --help sempre) ─────

def test_probe_capabilities_is_cached_unless_forced(monkeypatch):
    from ai_bridge import agent_registry

    calls = []

    def fake_run(argv, timeout):
        calls.append(argv)
        return {'returncode': 0, 'stdout': '--review  run a review', 'stderr': ''}

    agent_registry.reset_cache()
    entry = {'id': 'codex', 'state': 'discovered', 'version': '1.0.0',
             'launch': {'executable': 'node', 'via': 'node-shim', 'script': 'codex.js'}}
    monkeypatch.setattr(agent_registry, 'discover',
                        lambda **kwargs: {'agents': [entry]})
    monkeypatch.setattr(agent_registry, '_probe_help',
                        lambda plan, flags, run: {'ok': True, 'flags': {}, 'observed': [], 'digest': ''})

    first = agent_registry.probe_capabilities('codex', force=False)
    second = agent_registry.probe_capabilities('codex', force=False)
    third = agent_registry.probe_capabilities('codex', force=True)

    assert first['cached'] is False
    assert second['cached'] is True
    assert third['cached'] is False
    agent_registry.reset_cache()
