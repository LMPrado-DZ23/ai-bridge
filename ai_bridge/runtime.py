"""Runtime de execução (UX1): liga política → plano → supervisor.

Este módulo é a **única** porta para executar um agente. Ele exige:

1. política habilitada (arquivo criado pelo humano, ver `execution_policy`);
2. aprovação explícita no pedido (`approved=True`);
3. pedido dentro da política (agente, workspace, timeout, saída);
4. plano de execução válido (flags observadas no `--help`, F2).

Sem (1), `execution_enabled()` é `False` e nada é criado.
"""
from __future__ import annotations

from pathlib import Path

from . import agent_registry
from .adapters import execution, process_runner
from .agent_jobs import JobStore, default_db_path
from .execution_policy import ExecutionPolicy, check, load_policy
from .supervisor import Supervisor

_POLICY_CACHE: dict = {'key': None, 'policy': None}
_SUPERVISOR: dict = {'key': None, 'instance': None}


def _policy_key(path) -> str:
    """Chave do cache inclui mtime/tamanho: revogar o arquivo tem efeito imediato."""
    import os

    from .execution_policy import POLICY_ENV

    try:
        stat = path.stat()
        fingerprint = f'{stat.st_mtime_ns}:{stat.st_size}'
    except OSError:
        fingerprint = 'absent'
    return f'{path}|{fingerprint}|{os.environ.get(POLICY_ENV, "")}'


def current_policy(*, refresh: bool = False) -> ExecutionPolicy:
    """Política efetiva (cacheada por caminho **e** conteúdo do arquivo)."""
    from .execution_policy import _policy_path

    path = _policy_path()
    key = _policy_key(path)
    if not refresh and _POLICY_CACHE['key'] == key and _POLICY_CACHE['policy'] is not None:
        return _POLICY_CACHE['policy']
    policy = load_policy()
    _POLICY_CACHE['key'] = key
    _POLICY_CACHE['policy'] = policy
    return policy


def reset_cache() -> None:
    _POLICY_CACHE['key'] = None
    _POLICY_CACHE['policy'] = None


def execution_enabled() -> bool:
    return current_policy().allows()


def _supervisor(policy: ExecutionPolicy, store: JobStore) -> Supervisor | None:
    """Supervisor único por (política, banco), iniciado no primeiro uso.

    Sem isso o job ficaria `queued` para sempre: `build_supervisor` sozinho não
    começa a drenar a fila.
    """
    key = (policy.source, str(store.path))
    if _SUPERVISOR['key'] != key or _SUPERVISOR['instance'] is None:
        supervisor = build_supervisor(policy, store=store)
        if supervisor is not None:
            supervisor.start()
        _SUPERVISOR['key'] = key
        _SUPERVISOR['instance'] = supervisor
    return _SUPERVISOR['instance']


def shutdown() -> None:
    """Para o supervisor em memória (chamado no encerramento do app)."""
    instance = _SUPERVISOR['instance']
    _SUPERVISOR['key'] = None
    _SUPERVISOR['instance'] = None
    if instance is not None:
        instance.stop()


def build_supervisor(policy: ExecutionPolicy | None = None, *,
                     store: JobStore | None = None) -> Supervisor | None:
    """Supervisor pronto, ou `None` quando a política não permite executar."""
    policy = policy or current_policy()
    if not policy.allows():
        return None
    store = store or JobStore(default_db_path())
    return Supervisor(store, process_runner.make_runner(_resolve), lease_seconds=30,
                      max_concurrency=policy.max_concurrent)


def _resolve(payload: dict):
    """payload -> (RunRequest, RunPlan). Guardado em memória, nunca em disco."""
    return payload['request'], payload['plan']


def submit(agent: str, mode: str, workspace: str, prompt: str, *,
           approved: bool = False, timeout: int | None = None,
           max_output: int | None = None,
           goal_id: str = '', goal_checkpoint_seq: int = 0,
           policy: ExecutionPolicy | None = None, supervisor: Supervisor | None = None,
           store: JobStore | None = None) -> dict:
    """Submete um job **se** política e aprovação permitirem. Não executa aqui.

    Sem `timeout`/`max_output`, herda o teto da própria política — o chamador
    não precisa (nem deve) adivinhar o orçamento autorizado.
    """
    policy = policy or current_policy()
    timeout = int(timeout) if timeout else policy.max_timeout_seconds
    max_output = int(max_output) if max_output else policy.max_output_bytes
    allowed, reason = check(policy, agent=agent, workspace=workspace,
                            timeout=timeout, max_output=max_output)
    if not allowed:
        return {'ok': False, 'blocked': True, 'execution_enabled': policy.allows(),
                'reason': reason, 'policy_source': policy.source}
    if approved is not True:
        return {'ok': False, 'blocked': True, 'execution_enabled': True,
                'reason': 'aprovação humana explícita é obrigatória'}

    try:
        request = execution.build_request(
            agent, prompt, workspace, mode=mode, consent=True,
            allowed_roots=policy.workspace_roots,
            limits=execution.Limits(timeout_seconds=int(timeout),
                                    max_output_bytes=int(max_output)))
    except (ValueError, PermissionError, execution.Unsupported) as exc:
        return {'ok': False, 'error': str(exc)}

    plan = agent_registry.launch_plan(agent)
    caps = agent_registry.probe_capabilities(agent)
    try:
        run_plan = execution.plan_run(request, plan, caps.get('flags', {}))
    except (ValueError, execution.Unsupported) as exc:
        return {'ok': False, 'error': str(exc), 'modes': caps.get('modes', {})}

    store = store or JobStore(default_db_path())
    active = store.count_active()
    if active >= policy.max_queue:
        return {'ok': False, 'blocked': True, 'execution_enabled': True,
                'reason': f'fila cheia ({active}/{policy.max_queue}); '
                          'aguarde ou cancele tarefas',
                'queue_size': active, 'max_queue': policy.max_queue}
    supervisor = supervisor or _supervisor(policy, store)
    if supervisor is None:                      # pragma: no cover - defensivo
        return {'ok': False, 'blocked': True, 'reason': 'supervisor indisponível'}

    payload = {'request': request, 'plan': run_plan}
    if goal_id or goal_checkpoint_seq:
        job = supervisor.submit(agent, payload, goal_id=goal_id,
                                goal_checkpoint_seq=goal_checkpoint_seq)
    else:
        # Mantém compatibilidade com supervisores injetados por integrações e
        # plugins antigos que implementam a assinatura mínima.
        job = supervisor.submit(agent, payload)
    return {'ok': True, 'job_id': job, 'agent': agent, 'mode': mode,
            'argv': list(run_plan.argv), 'stdin_prompt': run_plan.stdin_prompt,
            'cwd': run_plan.cwd, 'executed': False,
            'note': 'job enfileirado; o supervisor executa em background'}


def jobs_db() -> Path:
    return default_db_path()
