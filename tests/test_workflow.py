"""Workflow DAG (F5): validação, ondas, estados explícitos e stop-gate."""
import pytest

from ai_bridge import workflow


def task(task_id, *, deps=(), retries=0, idempotent=False, objective='fazer algo'):
    return {'id': task_id, 'objective': objective, 'depends_on': list(deps),
            'retries': retries, 'idempotent': idempotent}


def spec(*tasks, **overrides):
    base = {'name': 'demo', 'tasks': list(tasks)}
    base.update(overrides)
    return base


# ─── validação ─────────────────────────────────────────────────────────────

def test_minimal_workflow_is_valid():
    normalized = workflow.normalize(spec(task('a')))
    assert normalized['schema'] == workflow.SCHEMA
    assert normalized['tasks'][0]['id'] == 'a'


def test_executable_keys_are_refused():
    """Nada de `command`/`shell`/`eval` escondido na especificação."""
    for forbidden in ('command', 'shell', 'eval', 'run', 'script'):
        raw = task('a')
        raw[forbidden] = 'rm -rf /'
        with pytest.raises(workflow.WorkflowError, match='não suportada'):
            workflow.normalize(spec(raw))


def test_unknown_spec_key_is_refused():
    with pytest.raises(workflow.WorkflowError, match='não suportada'):
        workflow.normalize({**spec(task('a')), 'pre_hook': 'x'})


def test_empty_workflow_is_refused():
    with pytest.raises(workflow.WorkflowError, match='sem tarefas'):
        workflow.normalize(spec())


def test_duplicate_ids_are_refused():
    with pytest.raises(workflow.WorkflowError, match='duplicado'):
        workflow.normalize(spec(task('a'), task('a')))


@pytest.mark.parametrize('bad_id', ['A', '1a', 'a b', '', 'a' * 41, 'a/b'])
def test_invalid_ids_are_refused(bad_id):
    with pytest.raises(workflow.WorkflowError):
        workflow.normalize(spec(task(bad_id)))


def test_self_dependency_is_refused():
    with pytest.raises(workflow.WorkflowError, match='si mesma'):
        workflow.normalize(spec(task('a', deps=['a'])))


def test_unknown_dependency_is_refused():
    with pytest.raises(workflow.WorkflowError, match='inexistente'):
        workflow.normalize(spec(task('a', deps=['b'])))


def test_empty_objective_is_refused():
    with pytest.raises(workflow.WorkflowError, match='objetivo'):
        workflow.normalize(spec({'id': 'a', 'objective': '  '}))


def test_too_many_tasks_are_refused():
    many = [task(f't{i}') for i in range(workflow.MAX_TASKS + 1)]
    with pytest.raises(workflow.WorkflowError, match='tarefas'):
        workflow.normalize(spec(*many))


def test_retry_requires_idempotency():
    """V4: não repetir operação mutável sem garantia de idempotência."""
    with pytest.raises(workflow.WorkflowError, match='idempotente'):
        workflow.normalize(spec(task('a', retries=2, idempotent=False)))
    assert workflow.normalize(spec(task('a', retries=2, idempotent=True)))


def test_retries_above_the_limit_are_refused():
    with pytest.raises(workflow.WorkflowError, match='retries'):
        workflow.normalize(spec(task('a', retries=9, idempotent=True)))


def test_negative_timeout_is_refused():
    with pytest.raises(workflow.WorkflowError, match='timeout'):
        workflow.normalize(spec({**task('a'), 'timeout_seconds': -1}))


# ─── ciclo e profundidade ──────────────────────────────────────────────────

def test_direct_cycle_is_detected():
    with pytest.raises(workflow.WorkflowError, match='ciclo'):
        workflow.plan(spec(task('a', deps=['b']), task('b', deps=['a'])))


def test_long_cycle_is_detected():
    tasks = [task('a', deps=['c']), task('b', deps=['a']), task('c', deps=['b'])]
    with pytest.raises(workflow.WorkflowError, match='ciclo'):
        workflow.plan(spec(*tasks))


def test_depth_limit_is_enforced():
    tasks = [task('a')]
    for index in range(1, 6):
        tasks.append(task(f't{index}', deps=[tasks[-1]['id']]))
    with pytest.raises(workflow.WorkflowError, match='profundidade'):
        workflow.plan(spec(*tasks, max_depth=3))


# ─── plano / ondas ─────────────────────────────────────────────────────────

def test_independent_tasks_share_the_first_wave():
    plan = workflow.plan(spec(task('a'), task('b'), task('c')))
    assert plan['waves'] == [['a', 'b', 'c']]
    assert plan['depth'] == {'a': 0, 'b': 0, 'c': 0}


def test_dependent_tasks_go_to_later_waves():
    plan = workflow.plan(spec(task('a'), task('b', deps=['a']), task('c', deps=['b'])))
    assert plan['waves'] == [['a'], ['b'], ['c']]
    assert plan['order'] == ['a', 'b', 'c']


def test_mixed_graph_respects_dependencies():
    plan = workflow.plan(spec(
        task('plan'),
        task('impl', deps=['plan']),
        task('review', deps=['impl']),
        task('docs', deps=['impl']),
    ))
    assert plan['waves'] == [['plan'], ['impl'], ['review', 'docs']]


def test_plan_never_claims_execution():
    plan = workflow.plan(spec(task('a')))
    assert plan['executed'] is False
    assert plan['requires_human_approval'] is True


# ─── estados ───────────────────────────────────────────────────────────────

def test_initial_state_is_all_pending():
    state = workflow.initial_state(spec(task('a'), task('b')))
    assert {entry['state'] for entry in state['tasks'].values()} == {'pending'}


def test_ready_respects_dependencies():
    raw = spec(task('a'), task('b', deps=['a']))
    normalized = workflow.normalize(raw)
    state = workflow.initial_state(normalized)
    assert workflow.ready(normalized, state) == ['a']


def test_success_unlocks_the_next_task():
    normalized = workflow.normalize(spec(task('a'), task('b', deps=['a'])))
    state = workflow.initial_state(normalized)
    workflow.advance(normalized, state, 'a', 'succeeded')
    assert workflow.ready(normalized, state) == ['b']


def test_failure_blocks_dependents_instead_of_running_them():
    normalized = workflow.normalize(spec(
        task('a'), task('b', deps=['a']), task('c', deps=['b'])))
    state = workflow.initial_state(normalized)
    workflow.advance(normalized, state, 'a', 'failed')
    assert state['tasks']['a']['state'] == 'failed'
    assert state['tasks']['b']['state'] == 'blocked'
    assert state['tasks']['c']['state'] == 'blocked'
    assert workflow.finished(state) is True


def test_idempotent_task_is_retried_until_the_limit():
    normalized = workflow.normalize(spec(task('a', retries=2, idempotent=True)))
    state = workflow.initial_state(normalized)
    workflow.advance(normalized, state, 'a', 'failed')
    assert state['tasks']['a']['state'] == 'pending'
    workflow.advance(normalized, state, 'a', 'failed')
    assert state['tasks']['a']['state'] == 'pending'
    workflow.advance(normalized, state, 'a', 'failed')
    assert state['tasks']['a']['state'] == 'failed'


def test_task_without_retries_fails_immediately():
    normalized = workflow.normalize(spec(task('a')))
    state = workflow.initial_state(normalized)
    workflow.advance(normalized, state, 'a', 'failed')
    assert state['tasks']['a']['state'] == 'failed'


def test_advancing_a_finished_task_is_refused():
    normalized = workflow.normalize(spec(task('a')))
    state = workflow.initial_state(normalized)
    workflow.advance(normalized, state, 'a', 'succeeded')
    with pytest.raises(workflow.WorkflowError, match='terminou'):
        workflow.advance(normalized, state, 'a', 'failed')


def test_unknown_task_and_outcome_are_refused():
    normalized = workflow.normalize(spec(task('a')))
    state = workflow.initial_state(normalized)
    with pytest.raises(workflow.WorkflowError, match='desconhecida'):
        workflow.advance(normalized, state, 'z', 'succeeded')
    with pytest.raises(workflow.WorkflowError, match='inválido'):
        workflow.advance(normalized, state, 'a', 'talvez')


# ─── stop-gate ─────────────────────────────────────────────────────────────

def test_stop_gate_finishes_when_all_tasks_are_terminal():
    normalized = workflow.normalize(spec(task('a')))
    state = workflow.initial_state(normalized)
    workflow.advance(normalized, state, 'a', 'succeeded')
    assert workflow.stop_reason(normalized, state, iteration=0) == 'finished'


def test_stop_gate_respects_the_iteration_limit():
    normalized = workflow.normalize(spec(task('a'), stop_after_iterations=2))
    state = workflow.initial_state(normalized)
    assert workflow.stop_reason(normalized, state, iteration=1) == ''
    assert 'limite' in workflow.stop_reason(normalized, state, iteration=2)


def test_stop_gate_reacts_to_a_consensus_decision():
    normalized = workflow.normalize(spec(task('a')))
    state = workflow.initial_state(normalized)
    assert 'consenso' in workflow.stop_reason(normalized, state, iteration=0,
                                             decisions=['approved'])


def test_stop_gate_ignores_divergence_under_the_limit():
    normalized = workflow.normalize(spec(task('a'), stop_after_iterations=3))
    state = workflow.initial_state(normalized)
    assert workflow.stop_reason(normalized, state, iteration=0,
                                decisions=['divergent']) == ''


# ─── resumo e relatório ────────────────────────────────────────────────────

def test_summary_counts_states():
    normalized = workflow.normalize(spec(task('a'), task('b', deps=['a'])))
    state = workflow.initial_state(normalized)
    workflow.advance(normalized, state, 'a', 'succeeded')
    summary = workflow.summary(normalized, state)
    assert summary['counts']['succeeded'] == 1
    assert summary['counts']['pending'] == 1
    assert summary['finished'] is False


def test_render_lists_waves_and_no_auto_run():
    text = workflow.render(workflow.plan(spec(task('a'), task('b', deps=['a']))))
    assert 'onda 0: a' in text and 'onda 1: b' in text
    assert '**não**' in text
