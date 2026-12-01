"""Política de execução e runtime (UX1): o gate é auditável, não hardcoded.

Nenhum teste aqui executa um agente: a política decide, o runtime valida e o
supervisor recebe um payload falso.
"""
import json
import sys
import time
from datetime import date, timedelta

import pytest

from ai_bridge import execution_policy as policy_mod
from ai_bridge import runtime
from ai_bridge.agent_jobs import JobStore


def write_policy(tmp_path, **overrides) -> str:
    data = {
        'schema': policy_mod.SCHEMA,
        'enabled': True,
        'agents': ['codex'],
        'workspace_roots': [str(tmp_path)],
        'max_timeout_seconds': 600,
        'max_output_bytes': 1000,
        'max_concurrent': 1,
    }
    data.update(overrides)
    path = tmp_path / 'policy.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return str(path)


@pytest.fixture(autouse=True)
def clean_cache():
    runtime.reset_cache()
    yield
    runtime.reset_cache()


# ─── load_policy ───────────────────────────────────────────────────────────

def test_missing_policy_is_disabled(tmp_path):
    policy = policy_mod.load_policy(tmp_path / 'nao-existe.json')
    assert policy.enabled is False
    assert policy.allows() is False
    assert 'ausente' in policy.reason


def test_invalid_json_is_disabled(tmp_path):
    path = tmp_path / 'p.json'
    path.write_text('{nao é json', encoding='utf-8')
    policy = policy_mod.load_policy(path)
    assert policy.allows() is False


def test_wrong_schema_is_disabled(tmp_path):
    path = tmp_path / 'p.json'
    path.write_text(json.dumps({'schema': 'outro/v1', 'enabled': True}), encoding='utf-8')
    policy = policy_mod.load_policy(path)
    assert policy.allows() is False
    assert 'schema' in policy.reason


def test_enabled_policy_with_agents_and_roots_allows(tmp_path):
    policy = policy_mod.load_policy(write_policy(tmp_path))
    assert policy.enabled is True
    assert policy.allows() is True
    assert policy.agents == ('codex',)


def test_policy_without_agents_or_roots_does_not_allow(tmp_path):
    assert policy_mod.load_policy(write_policy(tmp_path, agents=[])).allows() is False
    assert policy_mod.load_policy(write_policy(tmp_path, workspace_roots=[])).allows() is False


def test_expired_policy_does_not_allow(tmp_path):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    policy = policy_mod.load_policy(write_policy(tmp_path, expires_at=yesterday))
    assert policy.expired() is True
    assert policy.allows() is False


def test_future_expiry_still_allows(tmp_path):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert policy_mod.load_policy(write_policy(tmp_path, expires_at=tomorrow)).allows() is True


def test_limits_are_clamped_to_ceiling(tmp_path):
    policy = policy_mod.load_policy(write_policy(
        tmp_path, max_timeout_seconds=99_999, max_output_bytes=99_999_999))
    assert policy.max_timeout_seconds == policy_mod.MAX_TIMEOUT_CEILING
    assert policy.max_output_bytes == policy_mod.MAX_OUTPUT_CEILING
    assert policy.warnings


# ─── check ─────────────────────────────────────────────────────────────────

def test_check_rejects_agent_not_in_policy(tmp_path):
    policy = policy_mod.load_policy(write_policy(tmp_path))
    ok, reason = policy_mod.check(policy, agent='claude', workspace=str(tmp_path),
                                  timeout=60, max_output=100)
    assert ok is False
    assert 'não autorizado' in reason


def test_check_rejects_workspace_outside_roots(tmp_path):
    workspace = tmp_path / 'permitido'
    workspace.mkdir()
    outside = tmp_path.parent
    policy = policy_mod.load_policy(write_policy(tmp_path, workspace_roots=[str(workspace)]))
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(outside),
                                  timeout=60, max_output=100)
    assert ok is False
    assert 'fora das raízes' in reason


def test_check_rejects_timeout_and_output_above_policy(tmp_path):
    policy = policy_mod.load_policy(write_policy(tmp_path))
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(tmp_path),
                                  timeout=601, max_output=100)
    assert ok is False and 'timeout' in reason
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(tmp_path),
                                  timeout=60, max_output=1001)
    assert ok is False and 'saída' in reason


def test_check_accepts_a_request_inside_the_policy(tmp_path):
    policy = policy_mod.load_policy(write_policy(tmp_path))
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(tmp_path),
                                  timeout=60, max_output=100)
    assert (ok, reason) == (True, '')


# ─── runtime ───────────────────────────────────────────────────────────────

def test_runtime_is_disabled_without_policy(tmp_path, monkeypatch):
    monkeypatch.setenv(policy_mod.POLICY_ENV, str(tmp_path / 'ausente.json'))
    assert runtime.execution_enabled() is False


def test_runtime_follows_the_policy_file(tmp_path, monkeypatch):
    monkeypatch.setenv(policy_mod.POLICY_ENV, write_policy(tmp_path))
    assert runtime.execution_enabled() is True


def test_submit_blocks_without_policy(tmp_path, monkeypatch):
    monkeypatch.setenv(policy_mod.POLICY_ENV, str(tmp_path / 'ausente.json'))
    result = runtime.submit('codex', 'delegate', str(tmp_path), 'p', approved=True)
    assert result['ok'] is False
    assert result['blocked'] is True
    assert result['execution_enabled'] is False


def test_submit_blocks_without_human_approval(tmp_path, monkeypatch):
    monkeypatch.setenv(policy_mod.POLICY_ENV, write_policy(tmp_path))
    result = runtime.submit('codex', 'delegate', str(tmp_path), 'p', approved=False)
    assert result['blocked'] is True
    assert 'aprovação' in result['reason']


def test_submit_blocks_agent_outside_policy(tmp_path, monkeypatch):
    monkeypatch.setenv(policy_mod.POLICY_ENV, write_policy(tmp_path, agents=['claude']))
    result = runtime.submit('codex', 'delegate', str(tmp_path), 'p', approved=True)
    assert result['blocked'] is True
    assert 'não autorizado' in result['reason']


@pytest.fixture
def fake_agent(monkeypatch):
    from ai_bridge import agent_registry
    from ai_bridge.adapters.contract import LaunchPlan

    plan = LaunchPlan(executable='node', extra_args=('codex.js',), via='node-shim',
                      script='codex.js')
    monkeypatch.setattr(agent_registry, 'launch_plan', lambda *a, **k: plan)
    monkeypatch.setattr(agent_registry, 'probe_capabilities',
                        lambda *a, **k: {'flags': {'exec': True},
                                         'modes': {'delegate': True}})
    return plan


class RecordingSupervisor:
    def __init__(self, store):
        self.store = store
        self.submitted = []

    def submit(self, agent, payload, *, idempotency_key=None):
        job = self.store.create(agent, idempotency_key=idempotency_key)
        self.submitted.append((job, agent, payload))
        return job


def test_submit_enqueues_only_after_policy_and_approval(tmp_path, monkeypatch, fake_agent):
    monkeypatch.setenv(policy_mod.POLICY_ENV, write_policy(tmp_path))
    store = JobStore(tmp_path / 'jobs.db')
    supervisor = RecordingSupervisor(store)

    result = runtime.submit('codex', 'delegate', str(tmp_path), 'revise o diff',
                            approved=True, timeout=60, max_output=500,
                            store=store, supervisor=supervisor)

    assert result['ok'] is True
    assert result['executed'] is False
    assert result['stdin_prompt'] is True
    assert result['argv'][-1] == '-'
    job, agent, payload = supervisor.submitted[0]
    assert job == result['job_id']
    assert agent == 'codex'
    assert payload['request'].prompt == 'revise o diff'
    # nada de prompt persistido no banco
    row = store.get(job)
    assert 'revise o diff' not in json.dumps(row)


def test_build_supervisor_is_none_without_policy(tmp_path, monkeypatch):
    monkeypatch.setenv(policy_mod.POLICY_ENV, str(tmp_path / 'ausente.json'))
    assert runtime.build_supervisor() is None


def test_submitted_job_is_actually_processed_by_the_singleton(tmp_path, monkeypatch, fake_agent):
    """Achado real: sem iniciar o supervisor, o job ficaria `queued` para sempre."""
    from ai_bridge.adapters import process_runner
    from ai_bridge.supervisor import RunnerResult

    monkeypatch.setenv(policy_mod.POLICY_ENV, write_policy(tmp_path))
    monkeypatch.setattr(process_runner, 'run_plan',
                        lambda *a, **k: RunnerResult(returncode=0, output='ok',
                                                     output_bytes=2))
    runtime.reset_cache()
    store = JobStore(tmp_path / 'jobs.db')
    try:
        result = runtime.submit('codex', 'delegate', str(tmp_path), 'faca algo',
                                approved=True, store=store)
        assert result['ok'] is True
        job = result['job_id']
        deadline = time.time() + 10
        while time.time() < deadline and store.get(job)['state'] not in ('succeeded', 'failed'):
            time.sleep(0.05)
        assert store.get(job)['state'] == 'succeeded'
    finally:
        runtime.shutdown()


# ─── caminhos de erro do gate (cobertura de exceção) ───────────────────────

def test_policy_file_that_is_not_an_object_is_disabled(tmp_path):
    path = tmp_path / 'p.json'
    path.write_text('[1, 2, 3]', encoding='utf-8')
    policy = policy_mod.load_policy(path)
    assert policy.allows() is False
    assert 'formato inesperado' in policy.reason


def test_invalid_numeric_fields_fall_back_with_warnings(tmp_path):
    policy = policy_mod.load_policy(write_policy(
        tmp_path, max_timeout_seconds='muito', max_output_bytes=None, max_concurrent='x'))
    assert policy.max_timeout_seconds == 300
    assert policy.max_output_bytes == 200_000
    assert policy.max_concurrent == 1
    assert len(policy.warnings) >= 3


def test_policy_with_unreadable_bytes_is_disabled(tmp_path):
    path = tmp_path / 'p.json'
    path.write_bytes(b'\xff\xfe\x00invalido')
    policy = policy_mod.load_policy(path)
    assert policy.allows() is False
    assert 'ilegível' in policy.reason


def test_check_reports_expiry_explicitly(tmp_path):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    policy = policy_mod.load_policy(write_policy(tmp_path, expires_at=yesterday))
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(tmp_path),
                                  timeout=10, max_output=10)
    assert ok is False
    assert 'expirada' in reason


def test_check_rejects_a_workspace_that_does_not_exist(tmp_path):
    policy = policy_mod.load_policy(write_policy(tmp_path))
    ok, reason = policy_mod.check(policy, agent='codex',
                                  workspace=str(tmp_path / 'fantasma'),
                                  timeout=10, max_output=10)
    assert ok is False
    assert 'inacessível' in reason


def test_check_skips_a_root_that_cannot_be_resolved(tmp_path):
    policy = policy_mod.load_policy(write_policy(
        tmp_path, workspace_roots=[str(tmp_path / 'sumiu')]))
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(tmp_path),
                                  timeout=10, max_output=10)
    assert ok is False
    assert 'fora das raízes' in reason


def test_check_without_roots_is_refused(tmp_path):
    policy = policy_mod.load_policy(write_policy(tmp_path, workspace_roots=[]))
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(tmp_path),
                                  timeout=10, max_output=10)
    assert ok is False
    assert 'sem raiz' in reason or 'nenhuma raiz' in reason


def test_malformed_expiry_date_does_not_allow(tmp_path):
    """Data inválida não deve liberar nada (falha fechada)."""
    policy = policy_mod.load_policy(write_policy(tmp_path, expires_at='31/12/2026'))
    assert policy.expired() is True
    assert policy.allows() is False


def test_commonpath_error_counts_as_outside(tmp_path, monkeypatch):
    """Unidades diferentes no Windows fazem commonpath levantar; não pode liberar."""
    import os as _os

    policy = policy_mod.load_policy(write_policy(tmp_path))
    monkeypatch.setattr(_os.path, 'commonpath',
                        lambda paths: (_ for _ in ()).throw(ValueError('drives')))
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(tmp_path),
                                  timeout=10, max_output=10)
    assert ok is False
    assert 'fora das raízes' in reason


# ─── backpressure (max_queue) ──────────────────────────────────────────────

def test_max_queue_defaults_and_clamps(tmp_path):
    assert policy_mod.load_policy(write_policy(tmp_path)).max_queue == 50
    invalid = policy_mod.load_policy(write_policy(tmp_path, max_queue='muitos'))
    assert invalid.max_queue == 50
    assert any('max_queue' in w for w in invalid.warnings)
    huge = policy_mod.load_policy(write_policy(tmp_path, max_queue=10**9))
    assert huge.max_queue == policy_mod.MAX_QUEUE_CEILING


def test_submit_refuses_when_the_queue_is_full(tmp_path, monkeypatch, fake_agent):
    monkeypatch.setenv(policy_mod.POLICY_ENV, write_policy(tmp_path, max_queue=1))
    store = JobStore(tmp_path / 'jobs.db')
    first = runtime.submit('codex', 'delegate', str(tmp_path), 'um', approved=True,
                           store=store, supervisor=RecordingSupervisor(store))
    assert first['ok'] is True

    second = runtime.submit('codex', 'delegate', str(tmp_path), 'dois', approved=True,
                            store=store, supervisor=RecordingSupervisor(store))
    assert second['ok'] is False
    assert second['blocked'] is True
    assert 'fila cheia' in second['reason']
    assert second['queue_size'] == 1


def test_revoking_the_policy_takes_effect_immediately(tmp_path, monkeypatch):
    """Cache não pode manter execução ligada depois de revogar o arquivo."""
    path = write_policy(tmp_path)
    monkeypatch.setenv(policy_mod.POLICY_ENV, path)
    assert runtime.execution_enabled() is True

    time.sleep(0.01)
    from pathlib import Path as _Path
    _Path(path).write_text(json.dumps({
        'schema': policy_mod.SCHEMA, 'enabled': False,
        'agents': ['codex'], 'workspace_roots': [str(tmp_path)],
    }), encoding='utf-8')

    assert runtime.execution_enabled() is False


def test_granting_the_policy_takes_effect_immediately(tmp_path, monkeypatch):
    path = tmp_path / 'policy.json'
    monkeypatch.setenv(policy_mod.POLICY_ENV, str(path))
    assert runtime.execution_enabled() is False          # ainda não existe

    time.sleep(0.01)
    write_policy(tmp_path)
    assert runtime.execution_enabled() is True


@pytest.mark.skipif(sys.platform != 'win32', reason='diferença de caixa só existe no Windows')
def test_windows_path_case_does_not_reject_a_valid_workspace(tmp_path):
    """`C:\\Work` e `c:\\work` são o mesmo diretório; não pode dar falso negativo."""
    policy = policy_mod.load_policy(write_policy(
        tmp_path, workspace_roots=[str(tmp_path).upper()]))
    ok, reason = policy_mod.check(policy, agent='codex', workspace=str(tmp_path),
                                  timeout=10, max_output=10)
    assert ok is True, reason


# ─── fail-closed sob edição (round 17) ───────────────────────────────────

def test_deleting_the_policy_disables_execution_despite_a_warm_cache(tmp_path, monkeypatch):
    """Apagar a política precisa desligar o gate, com cache já aquecido."""
    target = tmp_path / 'policy.json'
    target.write_text(json.dumps({
        'schema': policy_mod.SCHEMA, 'enabled': True, 'agents': ['codex'],
        'workspace_roots': [str(tmp_path)], 'max_timeout_seconds': 60,
        'max_output_bytes': 1000, 'max_concurrent': 1, 'max_queue': 5,
    }), encoding='utf-8')
    monkeypatch.setenv(policy_mod.POLICY_ENV, str(target))

    assert runtime.current_policy().enabled is True
    target.unlink()
    assert runtime.current_policy().enabled is False
    assert runtime.execution_enabled() is False


def test_rewriting_the_policy_disabled_turns_execution_off(tmp_path, monkeypatch):
    """Editar para `enabled: false` precisa vencer o cache na chamada seguinte."""
    target = tmp_path / 'policy.json'
    base = {'schema': policy_mod.SCHEMA, 'agents': ['codex'],
            'workspace_roots': [str(tmp_path)], 'max_timeout_seconds': 60,
            'max_output_bytes': 1000, 'max_concurrent': 1, 'max_queue': 5}
    target.write_text(json.dumps({**base, 'enabled': True}), encoding='utf-8')
    monkeypatch.setenv(policy_mod.POLICY_ENV, str(target))
    assert runtime.current_policy().enabled is True

    time.sleep(0.01)                     # mtime_ns precisa mudar
    target.write_text(json.dumps({**base, 'enabled': False}), encoding='utf-8')
    assert runtime.current_policy().enabled is False


def test_corrupt_policy_disables_execution(tmp_path, monkeypatch):
    target = tmp_path / 'policy.json'
    target.write_text('{"enabled": true,', encoding='utf-8')
    monkeypatch.setenv(policy_mod.POLICY_ENV, str(target))
    assert runtime.current_policy().enabled is False


# ── Criar política pela UI (com confirmação humana) ──────────────────────

def test_policy_requires_explicit_human_approval(tmp_path, monkeypatch):
    from ai_bridge import bridge, execution_policy
    monkeypatch.setenv(execution_policy.POLICY_ENV, str(tmp_path / 'p.json'))
    api = bridge.Bridge()
    res = api.create_execution_policy(['codex'], [str(tmp_path)], 7, 300, False)
    assert res['ok'] is False and 'autoriza' in res['error'].lower()
    assert not (tmp_path / 'p.json').exists()


def test_policy_rejects_unknown_agent_and_missing_root(tmp_path, monkeypatch):
    from ai_bridge import bridge, execution_policy
    monkeypatch.setenv(execution_policy.POLICY_ENV, str(tmp_path / 'p.json'))
    api = bridge.Bridge()
    assert api.create_execution_policy([], [str(tmp_path)], 7, 300, True)['ok'] is False
    assert api.create_execution_policy(['codex'], [], 7, 300, True)['ok'] is False
    missing = tmp_path / 'nao-existe'
    assert api.create_execution_policy(['codex'], [str(missing)], 7, 300, True)['ok'] is False
    assert api.create_execution_policy(['codex'], ['relativo'], 7, 300, True)['ok'] is False


def test_policy_written_enables_execution_and_expires(tmp_path, monkeypatch):
    from ai_bridge import bridge, execution_policy, runtime
    target = tmp_path / 'p.json'
    monkeypatch.setenv(execution_policy.POLICY_ENV, str(target))
    runtime.reset_cache()
    api = bridge.Bridge()
    res = api.create_execution_policy(['codex'], [str(tmp_path)], 5, 120, True)
    assert res['ok'] is True, res
    assert target.is_file()
    policy = execution_policy.load_policy(str(target))
    assert policy.enabled and policy.allows()
    assert policy.agents == ('codex',)
    assert policy.max_timeout_seconds == 120


def test_suite_does_not_see_the_host_policy():
    """Guarda contra a suíte depender da política real da máquina."""
    import os
    from pathlib import Path

    from ai_bridge import execution_policy, runtime

    override = os.environ.get(execution_policy.POLICY_ENV)
    assert override, 'conftest deve definir AI_BRIDGE_POLICY_FILE'
    assert Path(override) != execution_policy.DEFAULT_POLICY_PATH
    assert runtime.current_policy().allows() is False
