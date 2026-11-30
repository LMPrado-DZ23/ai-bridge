"""Runner real de processo (F3): sucesso, limite de saída, timeout e cancelamento.

Os processos usados aqui são comandos Python curtos (`sys.executable -c ...`),
nunca um agente de IA: isto valida a mecânica, não homologa integração.
"""
import sys
import threading
import time
from pathlib import Path

import pytest

from ai_bridge.adapters import execution, process_runner
from ai_bridge.supervisor import Supervisor
from ai_bridge.agent_jobs import JobStore


def _request(workspace, *, prompt='oi', timeout=10, limit=200_000, mode='delegate'):
    return execution.build_request('codex', prompt, workspace, mode=mode, consent=True,
                                   limits=execution.Limits(timeout_seconds=timeout,
                                                           max_output_bytes=limit))


def test_runs_and_captures_output(tmp_path):
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c', 'print("hello")'),
                             stdin_prompt=False, cwd=str(tmp_path),
                             limits=execution.Limits())
    result = process_runner.run_plan(_request(tmp_path), plan)
    assert result.returncode == 0
    assert 'hello' in result.output
    assert result.state() == 'succeeded'
    assert result.terminated == 'n/a'


def test_non_zero_exit_is_failure(tmp_path):
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c', 'raise SystemExit(3)'),
                             stdin_prompt=False, cwd=str(tmp_path),
                             limits=execution.Limits())
    result = process_runner.run_plan(_request(tmp_path), plan)
    assert result.returncode == 3
    assert result.state() == 'failed'


def test_output_is_bounded_but_the_child_still_finishes(tmp_path):
    script = 'print("A" * 5000)'
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c', script),
                             stdin_prompt=False, cwd=str(tmp_path),
                             limits=execution.Limits(max_output_bytes=100))
    result = process_runner.run_plan(_request(tmp_path, limit=100), plan)
    assert len(result.output) <= 100
    assert result.truncated is True
    assert result.output_bytes > 100
    assert result.returncode == 0


def test_prompt_is_delivered_on_stdin_and_not_on_argv(tmp_path):
    script = 'import sys; data = sys.stdin.read(); print("recebi", len(data))'
    prompt = 'linha secreta do prompt'
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c', script),
                             stdin_prompt=True, cwd=str(tmp_path),
                             limits=execution.Limits())
    result = process_runner.run_plan(_request(tmp_path, prompt=prompt), plan)
    assert result.returncode == 0
    assert f'recebi {len(prompt) + 1}' in result.output      # + \n
    assert prompt not in ' '.join(plan.argv)


def test_timeout_terminates_the_tree_and_reports_it(tmp_path):
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c', 'import time; time.sleep(30)'),
                             stdin_prompt=False, cwd=str(tmp_path),
                             limits=execution.Limits(timeout_seconds=1))
    started = time.time()
    result = process_runner.run_plan(_request(tmp_path, timeout=1), plan)
    elapsed = time.time() - started
    assert result.timed_out is True
    assert result.terminated == 'confirmed'
    assert result.state() == 'timed_out'
    assert result.returncode is None
    assert elapsed < 20


def test_cancel_event_terminates_the_tree(tmp_path):
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c', 'import time; time.sleep(30)'),
                             stdin_prompt=False, cwd=str(tmp_path),
                             limits=execution.Limits(timeout_seconds=60))
    event = threading.Event()
    threading.Timer(0.4, event.set).start()
    result = process_runner.run_plan(_request(tmp_path, timeout=60), plan,
                                     cancel_event=event)
    assert result.terminated == 'confirmed'
    assert result.state() != 'succeeded'


def test_supervisor_runs_a_real_process_end_to_end(tmp_path):
    """F3: supervisor + runner real, sem agente de IA."""
    store = JobStore(tmp_path / 'jobs.db')
    request = _request(tmp_path)
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c', 'print("supervisor ok")'),
                             stdin_prompt=False, cwd=str(tmp_path),
                             limits=execution.Limits())
    sup = Supervisor(store, process_runner.make_runner(lambda payload: (request, plan)))
    job = sup.submit('codex', {'anything': True})
    assert sup.run_once() == job
    assert store.get(job)['state'] == 'succeeded'


def test_supervisor_cancels_a_real_process_and_confirms(tmp_path):
    store = JobStore(tmp_path / 'jobs.db')
    request = _request(tmp_path, timeout=60)
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c', 'import time; time.sleep(30)'),
                             stdin_prompt=False, cwd=str(tmp_path),
                             limits=execution.Limits(timeout_seconds=60))
    sup = Supervisor(store, process_runner.make_runner(lambda payload: (request, plan)))
    job = sup.submit('codex', {})
    worker = threading.Thread(target=sup.run_once)
    worker.start()
    deadline = time.time() + 5
    while time.time() < deadline and store.get(job)['state'] != 'running':
        time.sleep(0.02)
    assert sup.cancel(job) == 'cancel_requested'
    worker.join(timeout=20)
    assert store.get(job)['state'] == 'cancelled'


def test_runner_never_uses_a_shell():
    source = Path(process_runner.__file__).read_text(encoding='utf-8')
    assert 'shell=True' not in source
    assert 'shell=False' in source


# ─── classificação de falha (F3/UX1) ───────────────────────────────────────

def test_classify_failure_labels_permission_and_unauthorized():
    kind, hint = process_runner.classify_failure('WARNING: Acesso negado. (os error 5)')
    assert kind == 'permission'
    assert 'permissão' in hint
    kind, _ = process_runner.classify_failure('ERROR: 401 Unauthorized: Missing bearer')
    assert kind == 'unauthorized'
    kind, _ = process_runner.classify_failure('invalid peer certificate: UnknownIssuer')
    assert kind == 'tls'
    assert process_runner.classify_failure('tudo certo') == ('', '')


def test_failed_run_records_only_the_label_never_the_output(tmp_path):
    plan = execution.RunPlan(agent='codex', mode='delegate',
                             argv=(sys.executable, '-c',
                                   'import sys; print("Acesso negado. (os error 5)"); raise SystemExit(1)'),
                             stdin_prompt=False, cwd=str(tmp_path),
                             limits=execution.Limits())
    result = process_runner.run_plan(_request(tmp_path), plan)
    assert result.state() == 'failed'
    assert result.failure_kind == 'permission'
    assert 'Acesso negado' not in result.failure_hint      # hint é rótulo, não saída


def test_supervisor_persists_the_failure_label(tmp_path):
    from ai_bridge.agent_jobs import JobStore
    from ai_bridge.supervisor import RunnerResult, Supervisor

    store = JobStore(tmp_path / 'jobs.db')
    sup = Supervisor(store, lambda payload, event: RunnerResult(
        returncode=1, failure_kind='unauthorized', failure_hint='faça login na CLI'))
    job = sup.submit('codex', {})
    sup.run_once()
    row = store.get(job)
    assert row['state'] == 'failed'
    assert row['failure_kind'] == 'unauthorized'
    assert row['failure_hint'] == 'faça login na CLI'


def test_supervisor_labels_unconfirmed_cancel(tmp_path):
    import threading
    from ai_bridge.agent_jobs import JobStore
    from ai_bridge.supervisor import RunnerResult, Supervisor

    started, release = threading.Event(), threading.Event()

    def runner(payload, event):
        started.set()
        release.wait(timeout=5)
        return RunnerResult(returncode=None, terminated='unknown')

    store = JobStore(tmp_path / 'jobs.db')
    sup = Supervisor(store, runner)
    job = sup.submit('codex', {})
    worker = threading.Thread(target=sup.run_once)
    worker.start()
    assert started.wait(timeout=5)
    sup.cancel(job)
    release.set()
    worker.join(timeout=5)
    row = store.get(job)
    assert row['state'] == 'failed'
    assert row['failure_kind'] == 'cancel_unconfirmed'


def test_oversized_prompt_is_refused_before_spawn():
    """No claude o prompt vai em argv: acima de 32k o spawn estoura no Windows."""
    from ai_bridge.adapters import execution

    huge = 'x' * (execution.MAX_PROMPT_BYTES + 1)
    with pytest.raises(ValueError, match='KiB'):
        execution.prepare_request('codex', huge, '.', mode='delegate')
