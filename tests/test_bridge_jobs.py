"""Contrato de Tarefas no desktop (UX1 backend): leitura, cancelamento e prévia.

Nada aqui executa um agente: a prévia monta o plano e a submissão está
bloqueada por política.
"""
import pytest

from ai_bridge import agent_registry
from ai_bridge.adapters import execution
from ai_bridge.adapters.contract import LaunchPlan
from ai_bridge.agent_jobs import JobStore
from ai_bridge.bridge import Bridge

CODEX_PLAN = LaunchPlan(executable='node', extra_args=('codex.js',), via='node-shim',
                        script='codex.js')
CODEX_CAPS = {'flags': {'exec': True, 'review': True, '--sandbox': True},
              'modes': {'review': True, 'delegate': True}}


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv('AI_BRIDGE_JOBS_DB', str(tmp_path / 'jobs.db'))
    return tmp_path / 'jobs.db'


def test_get_jobs_empty(isolated_db):
    payload = Bridge().get_jobs()
    assert payload['ok'] is True
    assert payload['count'] == 0
    assert payload['jobs'] == []
    assert payload['execution_enabled'] is False


def test_get_jobs_lists_seeded_job(isolated_db):
    job = JobStore(isolated_db).create('codex')
    payload = Bridge().get_jobs()
    assert payload['count'] == 1
    assert payload['jobs'][0]['id'] == job
    assert 'prompt' not in payload['jobs'][0]


def test_get_job_missing_is_reported(isolated_db):
    payload = Bridge().get_job('nao-existe')
    assert payload['ok'] is False
    assert 'não encontrado' in payload['error']


def test_cancel_job_queued_then_second_attempt_fails(isolated_db):
    job = JobStore(isolated_db).create('codex')
    first = Bridge().cancel_job(job)
    assert first == {'ok': True, 'id': job, 'state': 'cancelled'}
    second = Bridge().cancel_job(job)
    assert second['ok'] is False
    assert 'não é possível cancelar' in second['error']


def test_cancel_job_missing(isolated_db):
    payload = Bridge().cancel_job('nao-existe')
    assert payload['ok'] is False


# ─── prévia ────────────────────────────────────────────────────────────────

@pytest.fixture
def fake_codex(monkeypatch):
    monkeypatch.setattr(agent_registry, 'launch_plan', lambda *a, **k: CODEX_PLAN)
    monkeypatch.setattr(agent_registry, 'probe_capabilities',
                        lambda *a, **k: dict(CODEX_CAPS))
    return monkeypatch


def test_preview_builds_the_plan_without_executing(tmp_path, fake_codex):
    payload = Bridge().preview_agent_run('codex', 'delegate', str(tmp_path), 'revise o diff')
    assert payload['ok'] is True
    assert payload['executed'] is False
    assert payload['execution_enabled'] is False
    assert payload['argv'][-1] == '-'          # prompt por stdin
    assert payload['stdin_prompt'] is True
    assert payload['prompt_bytes'] == len('revise o diff'.encode())
    assert payload['blocked_reason']            # explica o gate
    assert 'revise o diff' not in ' '.join(payload['argv'])


def test_preview_surfaces_unsupported_mode(tmp_path, fake_codex):
    payload = Bridge().preview_agent_run('claude', 'review', str(tmp_path), 'revise')
    assert payload['ok'] is False or payload['blocked_reason']
    # claude não tem modo review: deve vir erro com os modos disponíveis
    assert payload['ok'] is False
    assert 'modes' in payload


def test_preview_rejects_bad_workspace(fake_codex, tmp_path):
    payload = Bridge().preview_agent_run('codex', 'delegate',
                                         str(tmp_path / 'nao-existe'), 'p')
    assert payload['ok'] is False


def test_preview_rejects_empty_prompt(tmp_path, fake_codex):
    payload = Bridge().preview_agent_run('codex', 'delegate', str(tmp_path), '   ')
    assert payload['ok'] is False


# ─── submissão ─────────────────────────────────────────────────────────────

def test_submit_is_blocked_while_execution_is_disabled(tmp_path):
    payload = Bridge().submit_agent_run('codex', 'delegate', str(tmp_path), 'p', approved=True)
    assert payload['ok'] is False
    assert payload['blocked'] is True
    assert payload['execution_enabled'] is False


def test_submit_requires_explicit_approval_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, 'EXECUTION_ENABLED', True)
    payload = Bridge().submit_agent_run('codex', 'delegate', str(tmp_path), 'p', approved=False)
    assert payload['blocked'] is True
    assert 'aprovação' in payload['reason']


def test_submit_does_not_pretend_to_start_a_job(tmp_path, monkeypatch):
    monkeypatch.setattr(execution, 'EXECUTION_ENABLED', True)
    payload = Bridge().submit_agent_run('codex', 'delegate', str(tmp_path), 'p', approved=True)
    assert payload['ok'] is False
    assert 'ainda não ligado' in payload['error']
