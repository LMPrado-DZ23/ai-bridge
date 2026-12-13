"""Supervisor (F3): fila, lease, heartbeat, cancelamento confirmado e timeout.

O runner é injetado: nenhum teste aqui executa um agente real.
"""
import threading
import time

import pytest

from ai_bridge.agent_jobs import JobStore
from ai_bridge.supervisor import RunnerResult, Supervisor


@pytest.fixture
def store(tmp_path):
    return JobStore(tmp_path / 'jobs.db')


def ok_runner(payload, event):
    return RunnerResult(returncode=0, output='ok', output_bytes=2)


def test_submit_then_run_marks_success(store):
    sup = Supervisor(store, ok_runner)
    job = sup.submit('codex', {'plan': 'x'})
    assert store.get(job)['state'] == 'queued'
    assert sup.run_once() == job
    assert store.get(job)['state'] == 'succeeded'


def test_failed_exit_marks_failed(store):
    sup = Supervisor(store, lambda payload, event: RunnerResult(returncode=2))
    job = sup.submit('codex', {})
    sup.run_once()
    assert store.get(job)['state'] == 'failed'


def test_timeout_is_a_state(store):
    sup = Supervisor(store, lambda payload, event: RunnerResult(
        returncode=None, timed_out=True, terminated='confirmed'))
    job = sup.submit('codex', {})
    sup.run_once()
    assert store.get(job)['state'] == 'timed_out'


def test_idempotency_key_reuses_the_same_job(store):
    sup = Supervisor(store, ok_runner)
    first = sup.submit('codex', {}, idempotency_key='abc')
    second = sup.submit('codex', {}, idempotency_key='abc')
    assert first == second
    assert len(store.list()) == 1


def test_job_records_goal_checkpoint_link_without_prompt(store):
    sup = Supervisor(store, ok_runner)
    job = sup.submit('codex', {'prompt': 'não persistir'},
                     goal_id='goal-1', goal_checkpoint_seq=3)
    row = store.get(job)
    assert row['goal_id'] == 'goal-1'
    assert row['goal_checkpoint_seq'] == 3
    assert 'prompt' not in row


def test_two_workers_never_claim_the_same_job(store):
    store.create('codex')
    first = store.claim_next(lease_seconds=30)
    second = store.claim_next(lease_seconds=30)
    assert first is not None
    assert second is None          # só havia um job na fila


def test_claim_is_fifo(store):
    first = store.create('codex')
    time.sleep(0.01)
    second = store.create('claude')
    assert store.claim_next() == first
    assert store.claim_next() == second


def test_heartbeat_renews_the_lease(store):
    job = store.create('codex')
    store.claim_next(lease_seconds=1)
    before = store.get(job)['lease_until']
    time.sleep(0.05)
    assert store.heartbeat(job, lease_seconds=120) is True
    assert store.get(job)['lease_until'] > before


def test_expired_lease_means_dead_worker_and_becomes_interrupted(store):
    job = store.create('codex')
    store.claim_next(lease_seconds=0.2)
    time.sleep(0.3)
    assert store.reclaim_expired() == 1
    assert store.get(job)['state'] == 'interrupted'


def test_heartbeat_keeps_a_live_job_from_being_reclaimed(store):
    job = store.create('codex')
    store.claim_next(lease_seconds=0.2)
    store.heartbeat(job, lease_seconds=120)
    assert store.reclaim_expired() == 0
    assert store.get(job)['state'] == 'running'


def test_cancel_queued_job_is_immediate(store):
    sup = Supervisor(store, ok_runner)
    job = sup.submit('codex', {})
    assert sup.cancel(job) == 'cancelled'
    assert store.get(job)['state'] == 'cancelled'
    assert sup.pending() == 0


def test_cancel_running_job_waits_for_confirmation(store):
    started = threading.Event()
    release = threading.Event()

    def slow_runner(payload, event):
        started.set()
        release.wait(timeout=5)
        return RunnerResult(returncode=0, terminated='confirmed')

    sup = Supervisor(store, slow_runner)
    job = sup.submit('codex', {})

    worker = threading.Thread(target=sup.run_once)
    worker.start()
    assert started.wait(timeout=5)
    assert sup.cancel(job) == 'cancel_requested'
    assert store.get(job)['state'] == 'cancel_requested'

    release.set()
    worker.join(timeout=5)
    # Só vira `cancelled` depois que o runner confirmou o término.
    assert store.get(job)['state'] == 'cancelled'


def test_cancel_with_unknown_termination_is_not_reported_as_cancelled(store):
    started = threading.Event()
    release = threading.Event()

    def stubborn_runner(payload, event):
        started.set()
        release.wait(timeout=5)
        return RunnerResult(returncode=None, terminated='unknown')

    sup = Supervisor(store, stubborn_runner)
    job = sup.submit('codex', {})
    worker = threading.Thread(target=sup.run_once)
    worker.start()
    assert started.wait(timeout=5)
    sup.cancel(job)
    release.set()
    worker.join(timeout=5)
    assert store.get(job)['state'] == 'failed'      # não fingimos cancelamento


def test_job_without_payload_after_restart_is_failed_not_guessed(store):
    job = store.create('codex')                      # simula job de outra sessão
    sup = Supervisor(store, ok_runner)
    sup.run_once()
    assert store.get(job)['state'] == 'failed'


def test_runner_exception_marks_job_failed_and_keeps_supervisor_alive(store):
    def broken(payload, event):
        raise RuntimeError('boom')

    sup = Supervisor(store, broken)
    job = sup.submit('codex', {})
    sup.run_once()
    assert store.get(job)['state'] == 'failed'
    assert 'boom' in sup._error


def test_drain_processes_the_queue_in_order(store):
    sup = Supervisor(store, ok_runner)
    jobs = [sup.submit('codex', {}) for _ in range(3)]
    done = sup.drain(limit=5)
    assert done == jobs
    assert all(store.get(job)['state'] == 'succeeded' for job in jobs)


def test_backpressure_limits_concurrency(store):
    sup = Supervisor(store, ok_runner, max_concurrency=1)
    assert sup.max_concurrency == 1


def test_start_and_stop_are_clean(store):
    sup = Supervisor(store, ok_runner, heartbeat_seconds=0.01)
    sup.start()
    job = sup.submit('codex', {})
    deadline = time.time() + 5
    while time.time() < deadline and store.get(job)['state'] != 'succeeded':
        time.sleep(0.02)
    sup.stop()
    assert store.get(job)['state'] == 'succeeded'
    assert sup._threads == []


def test_store_accepts_every_registered_agent(store):
    """O store valida contra o registro, não contra o runner legado."""
    from ai_bridge import agent_registry

    for spec in agent_registry.SPECS:
        job = store.create(spec.id)
        assert store.get(job)['agent'] == spec.id
    with pytest.raises(ValueError):
        store.create('nao-existe')


def test_runtime_does_not_import_the_legacy_runner():
    """`agents.py` não deve entrar no caminho de execução atual."""
    import pathlib as _pathlib

    for module in ('agent_jobs.py', 'supervisor.py', 'runtime.py'):
        source = (_pathlib.Path('ai_bridge') / module).read_text(encoding='utf-8')
        assert 'from ai_bridge.agents' not in source, module
        assert 'from .agents' not in source, module


# ─── retenção e limpeza (F3: "retenção e limpeza") ─────────────────────────

def _age(store, job, days):
    with store.connect() as db:
        db.execute("UPDATE jobs SET updated_epoch=? WHERE id=?",
                   (time.time() - days * 86400, job))


def test_prune_removes_only_old_terminal_jobs(store):
    old_failed = store.create('codex')
    store.transition(old_failed, 'queued', 'running')
    store.transition(old_failed, 'running', 'failed')
    _age(store, old_failed, 40)

    fresh_ok = store.create('claude')
    store.transition(fresh_ok, 'queued', 'running')
    store.transition(fresh_ok, 'running', 'succeeded')

    queued = store.create('codex')
    running = store.create('claude')
    store.claim_next(60)

    assert store.prune(30) == 1
    remaining = {job['id'] for job in store.list()}
    assert old_failed not in remaining
    assert {fresh_ok, queued, running} <= remaining


def test_prune_dry_run_does_not_delete(store):
    job = store.create('codex')
    store.transition(job, 'queued', 'running')
    store.transition(job, 'running', 'failed')
    _age(store, job, 10)
    assert store.prune(5, dry_run=True) == 1
    assert store.get(job)['state'] == 'failed'
    assert store.prune(5) == 1
    with pytest.raises(KeyError):
        store.get(job)


def test_prune_never_touches_cancel_requested(store):
    job = store.create('codex')
    store.transition(job, 'queued', 'running')
    store.transition(job, 'running', 'cancel_requested')
    _age(store, job, 400)
    assert store.prune(30) == 0
    assert store.get(job)['state'] == 'cancel_requested'


def test_count_active_counts_non_terminal_states(store):
    assert store.count_active() == 0
    store.create('codex')
    assert store.count_active() == 1
    store.claim_next(60)
    assert store.count_active() == 1


def test_long_job_keeps_its_lease_alive(store):
    """Sem heartbeat o lease venceria e outro worker marcaria o job como morto."""
    release = threading.Event()
    started = threading.Event()

    def slow(payload, event):
        started.set()
        release.wait(timeout=10)
        return RunnerResult(returncode=0)

    sup = Supervisor(store, slow, lease_seconds=1.0, heartbeat_seconds=0.2)
    job = sup.submit('codex', {})
    worker = threading.Thread(target=sup.run_once)
    worker.start()
    assert started.wait(timeout=5)

    # 1,5 s > lease de 1 s: sem batimento, reclaim_expired levaria o job.
    time.sleep(1.5)
    assert store.reclaim_expired() == 0
    assert store.get(job)['state'] == 'running'

    release.set()
    worker.join(timeout=10)
    assert store.get(job)['state'] == 'succeeded'


def test_heartbeat_stops_when_the_job_finishes(store):
    """O batimento não pode continuar depois do término (lease em job terminal)."""
    sup = Supervisor(store, lambda payload, event: RunnerResult(returncode=0),
                     lease_seconds=30, heartbeat_seconds=0.05)
    job = sup.submit('codex', {})
    sup.run_once()
    first = store.get(job)['updated_epoch']
    time.sleep(0.3)
    assert store.get(job)['updated_epoch'] == first      # nada renovando


# ─── motivos de falha: o histórico não pode dizer só "falhou" (round 16) ──

def test_job_claimed_without_payload_says_it_was_a_restart(store):
    """Reinício do app: o job não executou, e isso precisa ficar explícito."""
    from ai_bridge.supervisor import Supervisor

    def never_called(*_args, **_kwargs):          # pragma: no cover
        raise AssertionError('runner não deveria rodar sem payload')

    sup = Supervisor(store, never_called)
    job = sup.submit('codex', {'plan': 'x'})
    with sup._lock:
        sup._pending.clear()                      # simula reinício do processo
    assert sup.run_once() == job
    row = store.get(job)
    assert row['state'] == 'failed'
    assert row['failure_kind'] == 'restarted'
    assert 'reenvie' in row['failure_hint']


def test_runner_exception_records_internal_error(store):
    from ai_bridge.supervisor import Supervisor

    def explode(*_args, **_kwargs):
        raise RuntimeError('boom')

    sup = Supervisor(store, explode)
    job = sup.submit('codex', {'plan': 'x'})
    assert sup.run_once() == job
    row = store.get(job)
    assert row['state'] == 'failed'
    assert row['failure_kind'] == 'internal_error'
    assert 'boom' in row['failure_hint']


def test_internal_error_hint_is_bounded(store):
    from ai_bridge.supervisor import Supervisor

    def explode(*_args, **_kwargs):
        raise RuntimeError('x' * 5000)

    sup = Supervisor(store, explode)
    job = sup.submit('codex', {'plan': 'x'})
    sup.run_once()
    assert len(store.get(job)['failure_hint']) <= 200
