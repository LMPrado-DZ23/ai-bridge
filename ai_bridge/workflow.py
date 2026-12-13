"""Workflow DAG declarativo (F5): validação, ondas, estados e stop-gate.

O V4 pede *"execução sequencial/paralela com DAG acíclico, dependências... retry
limitado, aprovação humana, limites de tempo/custo/tokens/concorrência e
profundidade"*, com *"workflow declarativo validado, sem eval ou execução
arbitrária de código"*, *"estados explícitos e idempotência"* e *"stop review gate
opt-in com limite de iterações"*.

Este módulo **não executa nada**: valida a especificação, calcula ondas
paralelizáveis e mantém o estado explícito de cada tarefa. Executar é papel do
supervisor, com aprovação humana.
"""
from __future__ import annotations

import re

SCHEMA = 'ai_bridge.workflow/v1'

MAX_TASKS = 50
MAX_DEPTH = 8
MAX_ATTEMPTS = 3
MAX_CONCURRENCY = 8
MAX_PROMPT = 4000

TASK_STATES = ('pending', 'running', 'succeeded', 'failed', 'blocked', 'skipped')
TERMINAL = frozenset({'succeeded', 'failed', 'blocked', 'skipped'})

# Chaves aceitas. Qualquer outra é recusada: nada de `command`, `shell` ou `eval`
# escondido numa especificação que seria executada depois.
ALLOWED_TASK_KEYS = frozenset({'id', 'objective', 'agent', 'role', 'depends_on',
                               'retries', 'idempotent', 'timeout_seconds'})
ALLOWED_SPEC_KEYS = frozenset({'schema', 'name', 'tasks', 'max_concurrency',
                               'max_attempts', 'max_depth', 'stop_after_iterations'})
_ID_RE = re.compile(r'^[a-z][a-z0-9_-]{0,39}$')


class WorkflowError(ValueError):
    """Especificação inválida — o workflow não pode ser planejado."""


def _check_keys(raw: dict, allowed: frozenset, what: str) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise WorkflowError(f'{what} com chave não suportada: {unknown}')


def _task_id(value) -> str:
    text = str(value or '').strip()
    if not _ID_RE.match(text):
        raise WorkflowError(f'id inválido: {value!r} (use a-z, 0-9, - ou _, até 40)')
    return text


def _positive_int(value, *, default: int, field: str, maximum: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise WorkflowError(f'{field} inválido: booleano')
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise WorkflowError(f'{field} inválido: {value!r}') from exc
    if number < 0 or number > maximum:
        raise WorkflowError(f'{field} fora de 0..{maximum}: {number}')
    return number


def normalize_task(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise WorkflowError('tarefa precisa ser um objeto')
    _check_keys(raw, ALLOWED_TASK_KEYS, 'tarefa')
    task_id = _task_id(raw.get('id'))
    objective = str(raw.get('objective') or '').strip()
    if not objective:
        raise WorkflowError(f'tarefa {task_id} sem objetivo')
    if len(objective) > MAX_PROMPT:
        raise WorkflowError(f'tarefa {task_id} com objetivo acima de {MAX_PROMPT} caracteres')

    depends_on = raw.get('depends_on') or []
    if not isinstance(depends_on, list):
        raise WorkflowError(f'tarefa {task_id}: depends_on precisa ser lista')
    deps = []
    for item in depends_on:
        dep = _task_id(item)
        if dep == task_id:
            raise WorkflowError(f'tarefa {task_id} depende de si mesma')
        if dep not in deps:
            deps.append(dep)

    retries = _positive_int(raw.get('retries'), default=0, field=f'{task_id}.retries',
                            maximum=MAX_ATTEMPTS)
    idempotent = raw.get('idempotent') is True
    if retries and not idempotent:
        # V4: não repetir operação mutável sem garantia de idempotência.
        raise WorkflowError(
            f'tarefa {task_id} pede {retries} retry(s) mas não é idempotente')

    return {
        'id': task_id,
        'objective': objective,
        'agent': str(raw.get('agent') or '').strip(),
        'role': str(raw.get('role') or '').strip(),
        'depends_on': deps,
        'retries': retries,
        'idempotent': idempotent,
        'timeout_seconds': _positive_int(raw.get('timeout_seconds'), default=300,
                                         field=f'{task_id}.timeout_seconds',
                                         maximum=1800),
    }


def normalize(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise WorkflowError('especificação precisa ser um objeto')
    _check_keys(spec, ALLOWED_SPEC_KEYS, 'workflow')
    if spec.get('schema') not in (None, SCHEMA):
        raise WorkflowError(f"schema inesperado: {spec.get('schema')!r}")

    tasks = spec.get('tasks')
    if not isinstance(tasks, list) or not tasks:
        raise WorkflowError('workflow sem tarefas')
    if len(tasks) > MAX_TASKS:
        raise WorkflowError(f'mais de {MAX_TASKS} tarefas')

    normalized = [normalize_task(item) for item in tasks]
    ids = [task['id'] for task in normalized]
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    if duplicates:
        raise WorkflowError(f'id duplicado: {duplicates}')

    known = set(ids)
    for task in normalized:
        missing = [dep for dep in task['depends_on'] if dep not in known]
        if missing:
            raise WorkflowError(f'tarefa {task["id"]} depende de inexistente: {missing}')

    return {
        'schema': SCHEMA,
        'name': str(spec.get('name') or 'workflow').strip()[:80],
        'tasks': normalized,
        'max_concurrency': max(1, _positive_int(spec.get('max_concurrency'), default=1,
                                                field='max_concurrency',
                                                maximum=MAX_CONCURRENCY)),
        'max_attempts': max(1, _positive_int(spec.get('max_attempts'), default=MAX_ATTEMPTS,
                                             field='max_attempts', maximum=MAX_ATTEMPTS)),
        'max_depth': max(1, _positive_int(spec.get('max_depth'), default=MAX_DEPTH,
                                          field='max_depth', maximum=MAX_DEPTH)),
        'stop_after_iterations': max(1, _positive_int(spec.get('stop_after_iterations'),
                                                      default=1,
                                                      field='stop_after_iterations',
                                                      maximum=20)),
    }


def depth_of(spec: dict) -> dict:
    """Profundidade de cada tarefa (0 = sem dependências), detectando ciclo."""
    by_id = {task['id']: task for task in spec['tasks']}
    depth: dict[str, int] = {}
    visiting: set[str] = set()

    def visit(task_id: str) -> int:
        if task_id in depth:
            return depth[task_id]
        if task_id in visiting:
            raise WorkflowError(f'ciclo no workflow envolvendo {task_id}')
        visiting.add(task_id)
        deps = by_id[task_id]['depends_on']
        value = 0 if not deps else 1 + max(visit(dep) for dep in deps)
        visiting.discard(task_id)
        depth[task_id] = value
        return value

    for task in spec['tasks']:
        visit(task['id'])
    if depth and max(depth.values()) >= spec['max_depth']:
        raise WorkflowError(f'profundidade {max(depth.values())} acima do limite '
                            f'{spec["max_depth"]}')
    return depth


def plan(spec: dict) -> dict:
    """Valida e devolve ordem topológica, ondas paralelizáveis e profundidade."""
    spec = spec if spec.get('schema') == SCHEMA else normalize(spec)
    depth = depth_of(spec)
    waves: list[list[str]] = []
    for level in range(max(depth.values()) + 1 if depth else 0):
        wave = [task['id'] for task in spec['tasks'] if depth[task['id']] == level]
        if wave:
            waves.append(wave)
    order = [task_id for wave in waves for task_id in wave]
    return {'schema': SCHEMA, 'name': spec['name'], 'waves': waves, 'order': order,
            'depth': depth, 'max_concurrency': spec['max_concurrency'],
            'requires_human_approval': True, 'executed': False}


def initial_state(spec: dict) -> dict:
    spec = spec if spec.get('schema') == SCHEMA else normalize(spec)
    return {'tasks': {task['id']: {'state': 'pending', 'attempts': 0,
                                   'retries': task['retries'],
                                   'idempotent': task['idempotent']}
                      for task in spec['tasks']}}


def ready(spec: dict, state: dict) -> list[str]:
    """Tarefas pendentes cujas dependências concluíram."""
    by_id = {task['id']: task for task in spec['tasks']}
    ready_ids = []
    for task in spec['tasks']:
        entry = state['tasks'][task['id']]
        if entry['state'] != 'pending':
            continue
        if entry['attempts'] >= max(1, entry['retries']) + 1:
            continue
        deps = by_id[task['id']]['depends_on']
        if all(state['tasks'][dep]['state'] == 'succeeded' for dep in deps):
            ready_ids.append(task['id'])
    return ready_ids


def advance(spec: dict, state: dict, task_id: str, outcome: str) -> dict:
    """Aplica um resultado. Dependência quebrada **bloqueia** em vez de adivinhar."""
    if task_id not in state['tasks']:
        raise WorkflowError(f'tarefa desconhecida: {task_id}')
    if outcome not in ('succeeded', 'failed', 'skipped'):
        raise WorkflowError(f'resultado inválido: {outcome!r}')
    entry = state['tasks'][task_id]
    if entry['state'] in TERMINAL:
        raise WorkflowError(f'tarefa {task_id} já terminou em {entry["state"]}')

    entry['attempts'] += 1
    if outcome == 'failed' and entry['retries'] and entry['idempotent'] \
            and entry['attempts'] <= entry['retries']:
        entry['state'] = 'pending'          # retry só para operação idempotente
        return state

    entry['state'] = outcome
    if outcome != 'succeeded':
        _block_dependents(spec, state, task_id)
    return state


def _block_dependents(spec: dict, state: dict, failed_id: str) -> None:
    changed = True
    blocked = {failed_id}
    while changed:
        changed = False
        for task in spec['tasks']:
            entry = state['tasks'][task['id']]
            if entry['state'] != 'pending':
                continue
            if any(dep in blocked for dep in task['depends_on']):
                entry['state'] = 'blocked'
                blocked.add(task['id'])
                changed = True


def finished(state: dict) -> bool:
    return all(entry['state'] in TERMINAL for entry in state['tasks'].values())


def stop_reason(spec: dict, state: dict, *, iteration: int,
                decisions=()) -> str:
    """Stop-gate opt-in: para por limite ou decisão, nunca por loop infinito."""
    if finished(state):
        return 'finished'
    if iteration >= spec['stop_after_iterations']:
        return f'limite de {spec["stop_after_iterations"]} iteração(ões) atingido'
    for decision in decisions:
        if decision in ('approved', 'rejected'):
            return f'consenso {decision}'
    return ''


def summary(spec: dict, state: dict) -> dict:
    counts = {name: 0 for name in TASK_STATES}
    for entry in state['tasks'].values():
        counts[entry['state']] += 1
    return {'schema': SCHEMA, 'name': spec['name'], 'tasks': len(spec['tasks']),
            'counts': counts, 'finished': finished(state),
            'pending': sorted(task_id for task_id, entry in state['tasks'].items()
                              if entry['state'] == 'pending')}


def render(plan_result: dict) -> str:
    lines = [f"## Workflow — {plan_result.get('name', '')}", '',
             f"- tarefas: {len(plan_result.get('order', []))}",
             f"- ondas: {len(plan_result.get('waves', []))}",
             f"- concorrência máxima: {plan_result.get('max_concurrency')}",
             '- execução automática: **não** (aprovação humana)']
    for index, wave in enumerate(plan_result.get('waves', [])):
        lines.append(f"- onda {index}: {', '.join(wave)}")
    return '\n'.join(lines) + '\n'
