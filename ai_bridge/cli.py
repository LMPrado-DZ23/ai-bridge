"""CLI do AI Bridge (F4).

Comandos estáveis, saída JSON opcional e exit codes fixos:

| código | significado |
|---|---|
| 0 | sucesso |
| 1 | erro de execução |
| 2 | uso inválido |
| 3 | recurso não encontrado |
| 4 | bloqueado por política (ex.: execução desligada) |

Sem subcomando, abre o aplicativo desktop (comportamento anterior preservado).
Nenhum comando imprime segredo: só contagens, caminhos e booleanos de estado.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_BLOCKED = 4

DB_ENV = 'AI_BRIDGE_JOBS_DB'


def _force_utf8() -> None:
    """Console do Windows é cp1252 por padrão; a saída é UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            try:
                reconfigure(encoding='utf-8', errors='replace')
            except (ValueError, OSError):
                pass


def jobs_db_path() -> Path:
    from .agent_jobs import default_db_path
    return default_db_path()


def _emit(payload: dict, as_json: bool, lines: list[str]) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        for line in lines:
            print(line)


def _store():
    from .agent_jobs import JobStore
    return JobStore(jobs_db_path())


def goal_path() -> Path:
    from .goal_state import default_path
    return default_path()


def _goal_public(payload):
    return {key: payload[key] for key in (
        'schema', 'goal_id', 'objective', 'phase', 'status', 'checkpoint_seq',
        'completed_stages', 'checkpoint', 'created_at', 'updated_at') if key in payload}


def cmd_goal_status(args) -> int:
    from .goal_state import GoalStore
    try:
        payload = GoalStore(goal_path()).load()
    except ValueError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [str(exc)])
        return EXIT_ERROR
    if payload is None:
        _emit({'ok': True, 'goal': None}, args.json, ['nenhum goal ativo'])
        return EXIT_OK
    public = _goal_public(payload)
    _emit({'ok': True, 'goal': public}, args.json,
          [f"{public['goal_id']}: {public['status']} · {public['phase']} · checkpoint {public['checkpoint_seq']}"])
    return EXIT_OK


def cmd_goal_start(args) -> int:
    from .goal_state import GoalStore
    try:
        payload = GoalStore(goal_path()).start(args.objective, phase=args.phase,
                                              authorized_files=args.file or [])
    except ValueError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [str(exc)])
        return EXIT_ERROR
    _emit({'ok': True, 'goal': _goal_public(payload)}, args.json,
          [f"goal iniciado: {payload['goal_id']}"])
    return EXIT_OK


def cmd_goal_checkpoint(args) -> int:
    from .goal_state import GoalStore
    try:
        payload = GoalStore(goal_path()).checkpoint(
            stage=args.stage, note=args.note or '',
            completed_stages=args.completed or [], expected_seq=args.expected_seq)
    except ValueError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [str(exc)])
        return EXIT_ERROR
    _emit({'ok': True, 'goal': _goal_public(payload)}, args.json,
          [f"checkpoint {payload['checkpoint_seq']}: {payload['phase']}"])
    return EXIT_OK


# ─── doctor ────────────────────────────────────────────────────────────────

def _secrets_posture() -> dict:
    """Onde há segredo e se ele está restrito ao dono do arquivo."""
    from . import fs_security, proxy_auth, task_results

    itens = []
    for rotulo, caminho in (
            ('cofre de tokens', proxy_auth.tokens_file()),
            ('chave de resultados', task_results._key_path()),
            ('banco de resultados', task_results.db_path()),
    ):
        try:
            existe = Path(caminho).exists()
        except OSError:
            existe = False
        if not existe:
            itens.append({'what': rotulo, 'path': str(caminho), 'exists': False,
                          'owner_only': None})
            continue
        estado = fs_security.owner_only(caminho)
        detalhe = estado.get('error', '')
        if not detalhe and estado.get('ok') is False:
            entradas = estado.get('entries')
            detalhe = (f'{entradas} entrada(s) de ACL; esperado apenas o dono'
                       if entradas else 'restrição não verificada')
        itens.append({'what': rotulo, 'path': str(caminho), 'exists': True,
                      'owner_only': bool(estado.get('ok')), 'detail': detalhe})
    try:
        clientes = list(proxy_auth.client_dir().glob('*.token'))
    except OSError:
        clientes = []
    inseguros = [str(item) for item in clientes
                 if not fs_security.owner_only(item).get('ok')]
    itens.append({'what': 'segredos de cliente', 'count': len(clientes),
                  'owner_only': not inseguros,
                  'detail': ', '.join(inseguros[:3])})
    return {'ok': True, 'items': itens,
            'all_owner_only': all(item['owner_only'] is not False for item in itens)}


def cmd_doctor(args) -> int:
    # R6: por que a janela nativa não abre (ou abre) — sempre explicado.
    try:
        from . import desktop_probe

        _desktop = desktop_probe.probe()
    except Exception as exc:      # noqa: BLE001 - diagnóstico não pode derrubar o doctor
        _desktop = {'ok': False, 'error': str(exc)}
    from . import agent_registry, runtime, version

    try:
        discovery = agent_registry.discover()
        agents = [
            {'id': a['id'], 'state': a['state'], 'via': (a.get('launch') or {}).get('via'),
             'version': a.get('version')}
            for a in discovery['agents']
        ]
        error = ''
    except Exception as exc:            # noqa: BLE001 - doctor precisa reportar
        agents, error = [], f'{type(exc).__name__}: {exc}'

    try:
        jobs = len(_store().list(limit=1)) if jobs_db_path().exists() else 0
    except Exception:                   # noqa: BLE001
        jobs = 0

    payload = {
        'ok': True,
        'schema': 'ai_bridge.doctor/v1',
        'app': version.APP_NAME,
        'version': version.APP_VERSION,
        'python': platform.python_version(),
        'platform': sys.platform,
        'execution_enabled': runtime.execution_enabled(),
        'policy_source': runtime.current_policy().source,
        'agents': agents,
        'agents_discovered': sum(1 for a in agents if a['state'] == 'discovered'),
        'jobs_db': str(jobs_db_path()),
        'jobs_db_exists': jobs_db_path().exists(),
        'jobs_sample': jobs,
        'desktop': _desktop,
        'secrets': _secrets_posture(),
    }
    if error:
        payload['ok'] = False
        payload['error'] = error

    _segredos = payload.get('secrets') or {}
    lines = [
        f"{payload['app']} {payload['version']} · Python {payload['python']} · {payload['platform']}",
        f"execução de agentes: {'ligada' if payload['execution_enabled'] else 'desligada'}",
        f"agentes descobertos: {payload['agents_discovered']}/{len(agents)}",
    ] + [f"  {a['id']}: {a['state']}" + (f" ({a['version']})" if a['version'] else '')
         for a in agents] + [
        f"jobs db: {payload['jobs_db']} ({'existe' if payload['jobs_db_exists'] else 'ausente'})",
        'segredos: ' + ('restritos ao dono' if _segredos['all_owner_only']
                        else 'ATENÇÃO — há segredo sem restrição'),
        'desktop: ' + (((_desktop or {}).get('native_window_ready') and 'pré-requisitos ok (não testada)')
                       or 'janela nativa indisponível — ' + '; '.join(
                           (_desktop or {}).get('reasons') or ['motivo desconhecido'])),
    ]
    if getattr(args, 'quiet', False):
        # Hook e cron querem só o código de saída; texto aqui poluiria a sessão.
        return EXIT_OK if payload['ok'] else EXIT_ERROR
    _emit(payload, args.json, lines)
    return EXIT_OK if payload['ok'] else EXIT_ERROR


# ─── agents ────────────────────────────────────────────────────────────────

def cmd_agents_list(args) -> int:
    from . import agent_registry

    try:
        discovery = agent_registry.discover(force=bool(args.refresh))
    except Exception as exc:            # noqa: BLE001
        _emit({'ok': False, 'error': f'{type(exc).__name__}: {exc}'}, args.json, [])
        return EXIT_ERROR

    payload = {
        'ok': True,
        'schema': discovery['schema'],
        'counts': discovery['counts'],
        'execution_enabled': discovery['execution_enabled'],
        'agents': [
            {'id': a['id'], 'label': a['label'], 'state': a['state'],
             'installed': a['installed'], 'version': a['version'],
             'version_status': a['version_status'],
             'via': (a.get('launch') or {}).get('via'),
             'reason': a['reason']}
            for a in discovery['agents']
        ],
    }
    lines = [f"{a['id']:<10} {a['state']:<20} "
             f"{(a['version'] if a['version_status'] == 'ok' else '-') or '-'}"
             for a in payload['agents']]
    _emit(payload, args.json, lines)
    return EXIT_OK


# ─── jobs ──────────────────────────────────────────────────────────────────

def cmd_jobs_list(args) -> int:
    store = _store()
    jobs = store.list(state=args.state, limit=args.limit)
    from . import runtime
    payload = {'ok': True, 'schema': 'ai_bridge.jobs/v1', 'count': len(jobs),
               'execution_enabled': runtime.execution_enabled(), 'jobs': jobs}
    lines = [f"{j['id']}  {j['state']:<18} {j['agent']:<10} {j['updated']}" for j in jobs] \
        or ['nenhum job']
    _emit(payload, args.json, lines)
    return EXIT_OK


def _get_job(job_id: str):
    store = _store()
    try:
        return store.get(job_id)
    except KeyError:
        return None



def cmd_jobs_submit(args) -> int:
    """Submete um job pela única porta de execução (política + aprovação).

    Existe porque o comando `delegate` do plugin aponta para `jobs submit`; sem ele o
    comando do host falhava com "invalid choice". Nunca aprova sozinho: `--approve` é
    explícito e continua sujeito à política.
    """
    from . import runtime

    workspace = args.workspace or str(Path.cwd())
    resultado = runtime.submit(args.agent, args.mode, workspace, args.prompt,
                               approved=bool(args.approve),
                               timeout=args.timeout or None,
                               max_output=args.max_output or None,
                               goal_id=args.goal_id or '',
                               goal_checkpoint_seq=args.goal_checkpoint_seq or 0)
    if resultado.get('blocked'):
        _emit(resultado, args.json, [f"bloqueado: {resultado.get('reason', '')}"])
        return EXIT_BLOCKED
    if resultado.get('ok') is not True:
        _emit(resultado, args.json, [f"falhou: {resultado.get('error', resultado)}"])
        return EXIT_ERROR
    _emit(resultado, args.json, [f"job submetido: {resultado.get('job') or resultado}"] )
    return EXIT_OK


def cmd_jobs_resume(args) -> int:
    """Reenvia uma tarefa travada como NOVA execução, com o contexto do chamador.

    O AI Bridge não persiste prompt nem saída (política de privacidade), então não existe
    como reconstruir o pedido original: `--prompt` é obrigatório e o resultado é um job
    novo. Isso é "nova execução a partir de contexto anterior", nunca retomada nativa.
    """
    from . import runtime

    anterior = _get_job(args.id)
    if anterior is None:
        _emit({'ok': False, 'error': 'job não encontrado', 'id': args.id},
              args.json, [f"job não encontrado: {args.id}"])
        return EXIT_NOT_FOUND
    agente = args.agent or anterior['agent']
    resultado = runtime.submit(agente, args.mode, args.workspace or str(Path.cwd()),
                               args.prompt, approved=bool(args.approve),
                               timeout=args.timeout or None,
                               max_output=args.max_output or None,
                               goal_id=anterior.get('goal_id', ''),
                               goal_checkpoint_seq=anterior.get('goal_checkpoint_seq', 0))
    payload = {'ok': resultado.get('ok') is True, 'previous_job': args.id,
               'agent': agente, 'kind': 'rerun',
               'note': ('nova execução com o contexto que você passou; '
                        'prompt e saída do job anterior não são persistidos'),
               'result': resultado}
    if resultado.get('blocked'):
        _emit(payload, args.json,
              [f"bloqueado: {resultado.get('reason', '')}"])
        return EXIT_BLOCKED
    if resultado.get('ok') is not True:
        _emit(payload, args.json, [f"falhou: {resultado.get('error', resultado)}"])
        return EXIT_ERROR
    _emit(payload, args.json,
          [f"nova execução: {resultado.get('job') or resultado}",
           f"(job anterior {args.id}; não é retomada nativa do agente)"])
    return EXIT_OK

def cmd_jobs_status(args) -> int:
    job = _get_job(args.id)
    if job is None:
        _emit({'ok': False, 'error': 'job não encontrado', 'id': args.id},
              args.json, [f"job não encontrado: {args.id}"])
        return EXIT_NOT_FOUND
    _emit({'ok': True, 'job': job}, args.json,
          [f"{job['id']}: {job['state']} ({job['agent']})"])
    return EXIT_OK


def cmd_jobs_result(args) -> int:
    job = _get_job(args.id)
    if job is None:
        _emit({'ok': False, 'error': 'job não encontrado', 'id': args.id},
              args.json, [f"job não encontrado: {args.id}"])
        return EXIT_NOT_FOUND
    # Saída e prompt não são persistidos por política.
    payload = {'ok': True, 'id': job['id'], 'state': job['state'],
               'output_retained': False,
               'note': 'saída não é persistida por padrão; reenvie o job para obter resultado'}
    _emit(payload, args.json, [f"{job['id']}: {job['state']} — saída não persistida"])
    return EXIT_OK


def cmd_jobs_cancel(args) -> int:
    job = _get_job(args.id)
    if job is None:
        _emit({'ok': False, 'error': 'job não encontrado', 'id': args.id},
              args.json, [f"job não encontrado: {args.id}"])
        return EXIT_NOT_FOUND
    store = _store()
    try:
        state = store.cancel(args.id)
    except ValueError as exc:
        message = f"não é possível cancelar job em '{job['state']}': {exc}"
        _emit({'ok': False, 'error': message, 'id': args.id, 'state': job['state']},
              args.json, [message])
        return EXIT_ERROR
    _emit({'ok': True, 'id': args.id, 'state': state}, args.json,
          [f"{args.id}: {state}"])
    return EXIT_OK


def cmd_handoff_export(args) -> int:
    """Monta um handoff portátil (redigido) para outro agente."""
    from . import context_exchange as cx

    try:
        payload = cx.build(
            args.objective, args.workspace,
            decisions=list(args.decision or []),
            pending=list(args.pending or []),
            references=list(args.reference or []),
            tests=list(args.test or []),
            allowed_files=list(args.file or []),
            include_diff=not args.no_diff)
    except ValueError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [f'handoff inválido: {exc}'])
        return EXIT_ERROR

    text = cx.to_json(payload)
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass

    summary = cx.summary(payload)
    lines = [f"handoff: {summary['base_sha'][:8]} · {summary['diff_bytes']} bytes de diff"
             + (' (truncado)' if summary['diff_truncated'] else '')
             + f" · sha256 {summary['sha256'][:12]}"]
    if args.out:
        lines.append(f"gravado em {args.out}")
    _emit({'ok': True, 'summary': summary, **({} if args.out else {'handoff': payload})},
          args.json, lines)
    return EXIT_OK


def cmd_handoff_validate(args) -> int:
    """Valida schema e hash de um handoff recebido."""
    from . import context_exchange as cx

    path = Path(args.file)
    if not path.is_file():
        _emit({'ok': False, 'error': 'arquivo não encontrado', 'file': str(path)},
              args.json, [f'arquivo não encontrado: {path}'])
        return EXIT_NOT_FOUND
    try:
        payload = cx.from_json(path.read_text(encoding='utf-8'))
    except ValueError as exc:
        _emit({'ok': False, 'error': str(exc), 'file': str(path)},
              args.json, [f'handoff inválido: {exc}'])
        return EXIT_ERROR
    summary = cx.summary(payload)
    _emit({'ok': True, 'summary': summary}, args.json,
          [f"válido: {summary['objective']} · sha256 {summary['sha256'][:12]}"])
    return EXIT_OK


def cmd_review_check(args) -> int:
    """Valida, deduplica e verifica findings de revisão contra o workspace."""
    from . import review

    path = Path(args.file)
    if not path.is_file():
        _emit({'ok': False, 'error': 'arquivo não encontrado', 'file': str(path)},
              args.json, [f'arquivo não encontrado: {path}'])
        return EXIT_NOT_FOUND
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as exc:
        _emit({'ok': False, 'error': f'JSON inválido: {exc}'}, args.json, [])
        return EXIT_ERROR

    findings = raw.get('findings') if isinstance(raw, dict) else raw
    try:
        result = review.analyze(findings, args.workspace)
    except review.ReviewError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [f'findings inválidos: {exc}'])
        return EXIT_ERROR

    payload = {'ok': True, 'schema': result['schema'], 'total': result['total'],
               'counts': result['counts'], 'findings': result['findings']}
    if args.markdown:
        print(review.render(result))
    else:
        _emit(payload, args.json, [
            f"{result['total']} achado(s) · "
            + ' · '.join(f"{level}: {count}" for level, count in result['counts']['by_severity'].items() if count)
            + (f" · {result['counts']['unverified']} sem linha confirmada"
               if result['counts']['unverified'] else '')])

    if args.fail_on:
        threshold = review.SEVERITY_ORDER.index(args.fail_on)
        offenders = [f for f in result['findings']
                     if review.SEVERITY_ORDER.index(f['severity']) <= threshold]
        if offenders:
            return EXIT_ERROR
    return EXIT_OK


def cmd_consensus_check(args) -> int:
    """Sintetiza opiniões independentes. Nunca aprova por maioria, nunca faz merge."""
    from . import consensus

    path = Path(args.file)
    if not path.is_file():
        _emit({'ok': False, 'error': 'arquivo não encontrado', 'file': str(path)},
              args.json, [f'arquivo não encontrado: {path}'])
        return EXIT_NOT_FOUND
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as exc:
        _emit({'ok': False, 'error': f'JSON inválido: {exc}'}, args.json, [])
        return EXIT_ERROR

    opinions = raw.get('opinions') if isinstance(raw, dict) else raw
    try:
        result = consensus.synthesize(opinions, workspace=args.workspace)
        consensus.validate_result(result)
    except (consensus.ConsensusError, ValueError) as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [f'consenso inválido: {exc}'])
        return EXIT_ERROR

    if args.markdown:
        print(consensus.render(result))
    else:
        _emit({'ok': True, 'decision': result['decision'], 'reason': result['reason'],
               'auto_merge': result['auto_merge'], 'counts': result['counts'],
               'divergences': len(result['divergences']),
               'findings': len(result['findings']), 'consensus': result},
              args.json,
              [f"consenso: {result['decision']} — {result['reason']}"])

    if result['decision'] == 'approved':
        return EXIT_OK
    if result['decision'] == 'rejected':
        return EXIT_ERROR
    return EXIT_BLOCKED          # divergent/insufficient: decisão humana


def cmd_workflow_validate(args) -> int:
    """Valida um workflow declarativo e, com --plan, mostra ondas e profundidade."""
    from . import workflow

    path = Path(args.file)
    if not path.is_file():
        _emit({'ok': False, 'error': 'arquivo não encontrado', 'file': str(path)},
              args.json, [f'arquivo não encontrado: {path}'])
        return EXIT_NOT_FOUND
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as exc:
        _emit({'ok': False, 'error': f'JSON inválido: {exc}'}, args.json, [])
        return EXIT_ERROR

    try:
        normalized = workflow.normalize(raw)
        plan = workflow.plan(normalized)
    except workflow.WorkflowError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [f'workflow inválido: {exc}'])
        return EXIT_ERROR

    payload = {'ok': True, 'schema': plan['schema'], 'name': plan['name'],
               'tasks': len(plan['order']), 'waves': plan['waves'],
               'max_concurrency': plan['max_concurrency'],
               'executed': False, 'requires_human_approval': True}
    if args.markdown:
        print(workflow.render(plan))
    else:
        _emit(payload, args.json,
              [f"workflow válido: {payload['tasks']} tarefa(s) em "
               f"{len(plan['waves'])} onda(s) · não executa"])
    return EXIT_OK


def cmd_workspaces_list(args) -> int:
    from . import workspaces

    items = workspaces.listing()
    payload = {'ok': True, 'count': len(items), 'workspaces': items}
    lines = [f"{item['path']}  [{item.get('branch') or ('git' if item.get('git') else 'sem git')}]"
             + ('' if item.get('exists', True) else '  (ausente)') for item in items] or ['nenhum']
    _emit(payload, args.json, lines)
    return EXIT_OK


def cmd_workspaces_add(args) -> int:
    from . import workspaces

    try:
        entry = workspaces.add(args.path, label=args.label or '')
    except workspaces.WorkspaceError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [f'não adicionado: {exc}'])
        return EXIT_ERROR
    _emit({'ok': True, 'workspace': entry}, args.json,
          [f"adicionado: {entry['path']}" + (f" ({entry['branch']})" if entry.get('branch') else '')])
    return EXIT_OK


def cmd_workspaces_remove(args) -> int:
    from . import workspaces

    try:
        workspaces.remove(args.path)
    except workspaces.WorkspaceError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [f'não removido: {exc}'])
        return EXIT_ERROR
    _emit({'ok': True, 'removed': args.path}, args.json, [f"removido: {args.path}"])
    return EXIT_OK


def cmd_mcp_serve(args) -> int:
    from . import mcp_server
    return mcp_server.main([])


def cmd_jobs_prune(args) -> int:
    store = _store()
    removed = store.prune(args.older_than, dry_run=bool(args.dry_run))
    payload = {'ok': True, 'older_than_days': args.older_than,
               'dry_run': bool(args.dry_run), 'removed': removed,
               'remaining': store.count()}
    action = 'seriam removidos' if args.dry_run else 'removidos'
    _emit(payload, args.json, [f"{removed} job(s) {action} "
                               f"(mais de {args.older_than} dias)"])
    return EXIT_OK


# ─── parser ────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='ai-bridge',
        description='AI Bridge — gateway local de IAs e descoberta de agentes.',
        epilog='Sem subcomando, abre o aplicativo desktop.')
    sub = parser.add_subparsers(dest='command')

    doctor = sub.add_parser('doctor', help='diagnóstico do ambiente e dos agentes')
    doctor.add_argument('--json', action='store_true')
    doctor.add_argument('--quiet', action='store_true',
                        help='sem saída de texto; só o código de saída')
    doctor.set_defaults(func=cmd_doctor)

    agents = sub.add_parser('agents', help='agentes de código')
    agents_sub = agents.add_subparsers(dest='agents_command', required=True)
    agents_matrix = agents_sub.add_parser('matrix', help='capacidades medidas por agente')
    agents_matrix.add_argument('--force', action='store_true', help='ignora o cache')
    agents_matrix.add_argument('--installed-only', action='store_true')
    agents_matrix.add_argument('--json', action='store_true')
    agents_matrix.set_defaults(func=cmd_agents_matrix)

    agents_list = agents_sub.add_parser('list', help='lista agentes descobertos')
    agents_list.add_argument('--json', action='store_true')
    agents_list.add_argument('--refresh', action='store_true', help='ignora o cache de 30s')
    agents_list.set_defaults(func=cmd_agents_list)

    jobs = sub.add_parser('jobs', help='fila de tarefas')
    jobs_sub = jobs.add_subparsers(dest='jobs_command', required=True)
    jobs_list = jobs_sub.add_parser('list', help='lista jobs')
    jobs_list.add_argument('--json', action='store_true')
    jobs_list.add_argument('--state', default=None)
    jobs_list.add_argument('--limit', type=int, default=50)
    jobs_list.set_defaults(func=cmd_jobs_list)
    jobs_prune = jobs_sub.add_parser('prune', help='remove jobs antigos já concluídos')
    jobs_prune.add_argument('--older-than', type=int, default=30, dest='older_than',
                            help='dias de retenção (padrão 30)')
    jobs_prune.add_argument('--dry-run', action='store_true')
    jobs_prune.add_argument('--json', action='store_true')
    jobs_prune.set_defaults(func=cmd_jobs_prune)
    jobs_submit = jobs_sub.add_parser('submit', help='submete um job (política + --approve)')
    jobs_submit.add_argument('--agent', required=True)
    jobs_submit.add_argument('--mode', default='delegate')
    jobs_submit.add_argument('--workspace', default=None)
    jobs_submit.add_argument('--prompt', required=True)
    jobs_submit.add_argument('--timeout', type=int, default=0)
    jobs_submit.add_argument('--max-output', type=int, default=0, dest='max_output')
    jobs_submit.add_argument('--goal-id', default='', help='goal ativo ao qual o job pertence')
    jobs_submit.add_argument('--goal-checkpoint-seq', type=int, default=0)
    jobs_submit.add_argument('--approve', action='store_true',
                             help='aprovação humana explícita para este pedido')
    jobs_submit.add_argument('--json', action='store_true')
    jobs_submit.set_defaults(func=cmd_jobs_submit)

    jobs_resume = jobs_sub.add_parser(
        'resume', help='reenvia a tarefa travada como nova execução, com contexto seu')
    jobs_resume.add_argument('id')
    jobs_resume.add_argument('--prompt', required=True,
                             help='contexto/pedido a reenviar (o antigo não é persistido)')
    jobs_resume.add_argument('--agent', default=None)
    jobs_resume.add_argument('--mode', default='delegate')
    jobs_resume.add_argument('--workspace', default=None)
    jobs_resume.add_argument('--timeout', type=int, default=0)
    jobs_resume.add_argument('--max-output', type=int, default=0, dest='max_output')
    jobs_resume.add_argument('--approve', action='store_true')
    jobs_resume.add_argument('--json', action='store_true')
    jobs_resume.set_defaults(func=cmd_jobs_resume)

    for name, func, help_text in (
            ('status', cmd_jobs_status, 'estado de um job'),
            ('result', cmd_jobs_result, 'resultado de um job'),
            ('cancel', cmd_jobs_cancel, 'pede cancelamento de um job')):
        node = jobs_sub.add_parser(name, help=help_text)
        node.add_argument('id')
        node.add_argument('--json', action='store_true')
        node.set_defaults(func=func)

    goal = sub.add_parser('goal', help='objetivo durável e checkpoints redigidos')
    goal_sub = goal.add_subparsers(dest='goal_command', required=True)
    goal_status = goal_sub.add_parser('status', help='mostra o goal ativo')
    goal_status.add_argument('--json', action='store_true')
    goal_status.set_defaults(func=cmd_goal_status)
    goal_start = goal_sub.add_parser('start', help='inicia um goal sem persistir prompt/output')
    goal_start.add_argument('--objective', required=True)
    goal_start.add_argument('--phase', default='F1')
    goal_start.add_argument('--file', action='append')
    goal_start.add_argument('--json', action='store_true')
    goal_start.set_defaults(func=cmd_goal_start)
    goal_checkpoint = goal_sub.add_parser('checkpoint', help='grava checkpoint monotônico')
    goal_checkpoint.add_argument('--stage', required=True)
    goal_checkpoint.add_argument('--note', default='')
    goal_checkpoint.add_argument('--completed', action='append')
    goal_checkpoint.add_argument('--expected-seq', type=int, default=None)
    goal_checkpoint.add_argument('--json', action='store_true')
    goal_checkpoint.set_defaults(func=cmd_goal_checkpoint)

    handoff = sub.add_parser('handoff', help='contexto portátil entre agentes')
    handoff_sub = handoff.add_subparsers(dest='handoff_command', required=True)
    export = handoff_sub.add_parser('export', help='monta um handoff redigido')
    export.add_argument('--objective', required=True)
    export.add_argument('--workspace', default='.')
    export.add_argument('--out', default=None, help='arquivo de saída (padrão: stdout)')
    export.add_argument('--decision', action='append')
    export.add_argument('--pending', action='append')
    export.add_argument('--reference', action='append')
    export.add_argument('--test', action='append')
    export.add_argument('--file', action='append', help='restringe o diff a estes arquivos')
    export.add_argument('--no-diff', action='store_true')
    export.add_argument('--json', action='store_true')
    export.set_defaults(func=cmd_handoff_export)
    validate = handoff_sub.add_parser('validate', help='valida schema e hash')
    validate.add_argument('file')
    validate.add_argument('--json', action='store_true')
    validate.set_defaults(func=cmd_handoff_validate)

    review_parser = sub.add_parser('review', help='revisão estruturada de findings')
    review_sub = review_parser.add_subparsers(dest='review_command', required=True)
    check = review_sub.add_parser('check', help='valida, deduplica e verifica linhas')
    check.add_argument('file', help='JSON com a lista de findings')
    check.add_argument('--workspace', default='.', help='raiz usada para verificar linhas')
    check.add_argument('--markdown', action='store_true', help='saída em markdown')
    from .review import SEVERITY_ORDER
    check.add_argument('--fail-on', choices=list(SEVERITY_ORDER), default=None,
                       help='sai com código 1 se houver achado nesta gravidade ou pior')
    check.add_argument('--json', action='store_true')
    check.set_defaults(func=cmd_review_check)

    consensus_parser = sub.add_parser('consensus', help='consenso entre revisores')
    consensus_sub = consensus_parser.add_subparsers(dest='consensus_command', required=True)
    consensus_check = consensus_sub.add_parser('check', help='sintetiza opiniões independentes')
    consensus_check.add_argument('file', help='JSON com a lista de opiniões')
    consensus_check.add_argument('--workspace', default=None,
                                 help='confere as linhas dos achados contra este diretório')
    consensus_check.add_argument('--markdown', action='store_true')
    consensus_check.add_argument('--json', action='store_true')
    consensus_check.set_defaults(func=cmd_consensus_check)

    workflow_parser = sub.add_parser('workflow', help='workflow declarativo (DAG)')
    workflow_sub = workflow_parser.add_subparsers(dest='workflow_command', required=True)
    wf_validate = workflow_sub.add_parser('validate', help='valida e mostra as ondas')
    wf_validate.add_argument('file', help='JSON com a especificação do workflow')
    wf_validate.add_argument('--markdown', action='store_true')
    wf_validate.add_argument('--json', action='store_true')
    wf_validate.set_defaults(func=cmd_workflow_validate)

    wsp = sub.add_parser('workspaces', help='projetos autorizados')
    wsp_sub = wsp.add_subparsers(dest='workspaces_command', required=True)
    wsp_list = wsp_sub.add_parser('list', help='lista workspaces e o estado git')
    wsp_list.add_argument('--json', action='store_true')
    wsp_list.set_defaults(func=cmd_workspaces_list)
    wsp_add = wsp_sub.add_parser('add', help='autoriza um diretório')
    wsp_add.add_argument('path')
    wsp_add.add_argument('--label', default='')
    wsp_add.add_argument('--json', action='store_true')
    wsp_add.set_defaults(func=cmd_workspaces_add)
    wsp_rm = wsp_sub.add_parser('remove', help='remove um diretório autorizado')
    wsp_rm.add_argument('path')
    wsp_rm.add_argument('--json', action='store_true')
    wsp_rm.set_defaults(func=cmd_workspaces_remove)

    homologate_parser = sub.add_parser('homologate', help='homologação por agente (R5)')
    homologate_sub = homologate_parser.add_subparsers(dest='homologate_command', required=True)
    homologate_run = homologate_sub.add_parser('run', help='roda o que não custa e registra bloqueios')
    homologate_run.add_argument('--agent', action='append', default=[],
                                help='agente específico (repetível)')
    homologate_run.add_argument('--allow-cost', action='store_true',
                                help='permite execução real (exige política e aprovação)')
    homologate_run.add_argument('--out', default=None, help='salva o relatório JSON')
    homologate_run.add_argument('--json', action='store_true')
    homologate_run.set_defaults(func=cmd_homologate_run)

    plugin_parser = sub.add_parser('plugin', help='plugin opcional do Claude Code (R3)')
    plugin_sub = plugin_parser.add_subparsers(dest='plugin_command', required=True)
    plugin_validate = plugin_sub.add_parser('validate', help='valida com o host (claude plugin validate)')
    plugin_validate.add_argument('--out', default=None, help='pasta alternativa')
    plugin_validate.add_argument('--json', action='store_true')
    plugin_validate.set_defaults(func=cmd_plugin_validate)


    plugin_status = plugin_sub.add_parser('status', help='estado do plugin instalado')
    plugin_status.add_argument('--json', action='store_true')
    plugin_status.set_defaults(func=cmd_plugin_status)

    for nome, funcao, ajuda in (
            ('build', cmd_plugin_build, 'gera o plugin numa pasta (sem instalar)'),
            ('install', cmd_plugin_install, 'instala em ~/.claude/plugins/ai-bridge'),
            ('uninstall', cmd_plugin_uninstall, 'remove o plugin instalado')):
        comando = plugin_sub.add_parser(nome, help=ajuda)
        comando.add_argument('--out', default=None, help='pasta alternativa')
        comando.add_argument('--hooks', action='store_true',
                             help='inclui hooks de SessionStart/Stop (opt-in)')
        if nome != 'uninstall':
            comando.add_argument('--executable', default='ai-bridge')
        if nome == 'install':
            comando.add_argument('--force', action='store_true')
        comando.add_argument('--json', action='store_true')
        comando.set_defaults(func=funcao)

    gate_parser = sub.add_parser('gate', help='review gate opt-in (R3)')
    gate_sub = gate_parser.add_subparsers(dest='gate_command', required=True)
    gate_check = gate_sub.add_parser('check', help='decide continuar ou parar')
    gate_check.add_argument('--iteration', type=int, default=0)
    gate_check.add_argument('--elapsed', type=float, default=0.0)
    gate_check.add_argument('--tokens', type=int, default=0)
    gate_check.add_argument('--findings', type=int, default=0)
    gate_check.add_argument('--stop-hook', action='store_true',
                            help='modo hook: não falha o host')
    gate_check.add_argument('--json', action='store_true')
    gate_check.set_defaults(func=cmd_gate_check)

    sessions_parser = sub.add_parser('sessions', help='tipos de sessão (R2)')
    sessions_sub = sessions_parser.add_subparsers(dest='sessions_command', required=True)
    sessions_kinds = sessions_sub.add_parser('kinds', help='o que cada tipo de sessão é')
    sessions_kinds.add_argument('--agent', default=None)
    sessions_kinds.add_argument('--json', action='store_true')
    sessions_kinds.set_defaults(func=cmd_sessions_kinds)

    results_parser = sub.add_parser('results', help='resultados de tarefa (R2, opt-in)')
    results_sub = results_parser.add_subparsers(dest='results_command', required=True)

    resultados_status = results_sub.add_parser('status', help='estado do armazenamento')
    resultados_status.add_argument('--json', action='store_true')
    resultados_status.set_defaults(func=cmd_results_status)

    resultados_list = results_sub.add_parser('list', help='lista metadados')
    resultados_list.add_argument('--json', action='store_true')
    resultados_list.set_defaults(func=cmd_results_list)

    resultados_show = results_sub.add_parser('show', help='conteúdo de um resultado')
    resultados_show.add_argument('id')
    resultados_show.add_argument('--json', action='store_true')
    resultados_show.set_defaults(func=cmd_results_show)

    resultados_delete = results_sub.add_parser('delete', help='exclui por id, idade ou tudo')
    resultados_delete.add_argument('id', nargs='?')
    resultados_delete.add_argument('--older-than', type=int, default=None,
                                   help='exclui resultados com mais de N dias')
    resultados_delete.add_argument('--all', action='store_true', help='exclui tudo')
    resultados_delete.add_argument('--json', action='store_true')
    resultados_delete.set_defaults(func=cmd_results_delete)

    resultados_export = results_sub.add_parser('export', help='exporta com redação')
    resultados_export.add_argument('id')
    resultados_export.add_argument('--out', default=None)
    resultados_export.add_argument('--json', action='store_true')
    resultados_export.set_defaults(func=cmd_results_export)

    resultados_enable = results_sub.add_parser('enable', help='liga o armazenamento')
    resultados_enable.add_argument('--on', dest='on', action='store_true', default=True)
    resultados_enable.add_argument('--off', dest='on', action='store_false')
    resultados_enable.add_argument('--json', action='store_true')
    resultados_enable.set_defaults(func=cmd_results_enable)

    resultados_purge = results_sub.add_parser('purge', help='remove o que passou da retenção')
    resultados_purge.add_argument('--json', action='store_true')
    resultados_purge.set_defaults(func=cmd_results_purge)

    auth_parser = sub.add_parser('auth', help='tokens de acesso ao proxy (R1)')
    auth_sub = auth_parser.add_subparsers(dest='auth_command', required=True)

    auth_status = auth_sub.add_parser('status', help='tokens existentes e exigência')
    auth_status.add_argument('--json', action='store_true')
    auth_status.set_defaults(func=cmd_auth_status)

    auth_create = auth_sub.add_parser('create', help='cria um token e mostra uma vez')
    auth_create.add_argument('name')
    auth_create.add_argument('--scope', action='append', default=[],
                             help='inference, models:read ou admin (repetível)')
    auth_create.add_argument('--days', type=int, default=0, help='validade em dias')
    auth_create.add_argument('--json', action='store_true')
    auth_create.set_defaults(func=cmd_auth_create)

    auth_revoke = auth_sub.add_parser('revoke', help='revoga por nome ou id')
    auth_revoke.add_argument('name')
    auth_revoke.add_argument('--json', action='store_true')
    auth_revoke.set_defaults(func=cmd_auth_revoke)

    auth_rotate = auth_sub.add_parser('rotate', help='substitui o token mantendo o nome')
    auth_rotate.add_argument('name')
    auth_rotate.add_argument('--scope', action='append', default=[])
    auth_rotate.add_argument('--json', action='store_true')
    auth_rotate.set_defaults(func=cmd_auth_rotate)

    providers_parser = sub.add_parser('providers', help='diagnóstico de provedores')
    providers_sub = providers_parser.add_subparsers(dest='providers_command', required=True)
    providers_check = providers_sub.add_parser(
        'check', help='credencial, modelos e URL do request (sem chamar a API)')
    providers_check.add_argument('name', nargs='?', default='')
    providers_check.add_argument('--json', action='store_true')
    providers_check.set_defaults(func=cmd_providers_check)

    cfg_parser = sub.add_parser('config', help='exportar e importar configuracao')
    cfg_sub = cfg_parser.add_subparsers(dest='config_command', required=True)
    cfg_path = cfg_sub.add_parser('path', help='onde fica o config.json')
    cfg_path.add_argument('--json', action='store_true')
    cfg_path.set_defaults(func=cmd_config_path)
    cfg_export = cfg_sub.add_parser('export', help='exporta provedores e preferencias')
    cfg_export.add_argument('--out', default=None, help='arquivo de saida (padrao: stdout)')
    cfg_export.set_defaults(func=cmd_config_export)
    cfg_import = cfg_sub.add_parser('import', help='importa um arquivo exportado')
    cfg_import.add_argument('file')
    cfg_import.add_argument('--force', action='store_true',
                            help='sobrescreve provedor com o mesmo nome')
    cfg_import.add_argument('--json', action='store_true')
    cfg_import.set_defaults(func=cmd_config_import)

    mcp = sub.add_parser('mcp', help='servidor MCP')
    mcp_sub = mcp.add_subparsers(dest='mcp_command', required=True)
    serve = mcp_sub.add_parser(
        'serve', help='serve via stdio (protocolo MCP)',
        description='Serve o AI Bridge via stdio no protocolo MCP (stdout é só protocolo).')
    serve.set_defaults(func=cmd_mcp_serve)

    return parser



# ── Configuração: exportar / importar (recuperação e migração) ──────────────


def cmd_config_path(args) -> int:
    from . import config

    payload = {'ok': True, 'path': str(config.CONFIG_FILE),
               'exists': config.CONFIG_FILE.is_file()}
    _emit(payload, getattr(args, 'json', False),
          ['caminho: ' + str(config.CONFIG_FILE),
           'existe: ' + ('sim' if config.CONFIG_FILE.is_file() else 'não')])
    return EXIT_OK


def cmd_config_export(args) -> int:
    """Exporta provedores, destinos e preferências (sem segredos: chaves no keyring)."""
    import json as _json
    from urllib.parse import urlsplit

    from . import config
    from . import oauth as _oauth

    data = config.load()

    def _public_provider(item):
        if not isinstance(item, dict):
            return {}
        allowed = {'name', 'base_url', 'models', 'protocol', 'env_key'}
        clean = {key: item[key] for key in allowed if key in item}
        auth = item.get('auth')
        if isinstance(auth, dict):
            auth_allowed = {'kind', 'source', 'client_id', 'redirect_uri'}
            clean['auth'] = {key: auth[key] for key in auth_allowed if key in auth}
            if auth.get('token_url'):
                parsed = urlsplit(str(auth['token_url']))
                if not parsed.query and not parsed.username and not parsed.password:
                    clean['auth']['token_url'] = _oauth.safe_base_url(auth['token_url'])
        return clean

    payload = {
        'schema': 'ai_bridge.config/v1',
        'exported_at': __import__('datetime').datetime.now(
            __import__('datetime').timezone.utc).isoformat().replace('+00:00', 'Z'),
        'providers': [_public_provider(item) for item in data.get('providers') or []],
        'targets': data.get('targets') or [],
        'settings': data.get('settings') or {},
    }
    text = _json.dumps(payload, indent=2, ensure_ascii=False)
    if args.out:
        target = Path(args.out).expanduser()
        try:
            target.write_text(text, encoding='utf-8')
        except OSError as exc:
            _emit({'ok': False, 'error': f'sem permissão para gravar em {target}: {exc}'},
                  getattr(args, 'json', False),
                  [f'erro: não foi possível gravar em {target}'])
            return EXIT_BLOCKED
        _emit({'ok': True, 'path': str(target), 'providers': len(payload['providers'])},
              False, [f"{len(payload['providers'])} provedor(es) exportado(s) para {target}"])
    else:
        print(text)
    return EXIT_OK


def cmd_config_import(args) -> int:
    """Importa sem sobrescrever nada sem `--force`, com backup do arquivo atual."""
    import json as _json
    import shutil
    import time

    from . import config

    source = Path(args.file).expanduser()
    if not source.is_file():
        _emit({'ok': False, 'error': f'arquivo não encontrado: {source}'}, args.json, [])
        return EXIT_NOT_FOUND
    try:
        incoming = _json.loads(source.read_text('utf-8'))
    except Exception as exc:  # noqa: BLE001
        _emit({'ok': False, 'error': f'JSON inválido: {exc}'}, args.json, [])
        return EXIT_ERROR
    if not isinstance(incoming, dict):
        _emit({'ok': False, 'error': 'o arquivo precisa conter um objeto JSON'}, args.json, [])
        return EXIT_ERROR

    providers = incoming.get('providers') or []
    if not isinstance(providers, list):
        _emit({'ok': False, 'error': 'providers deve ser uma lista'}, args.json, [])
        return EXIT_ERROR

    current = config.load()
    config_file = config._config_file()
    backup = ''
    if config_file.is_file():
        backup = str(config_file.with_name(
            f"config.backup-{int(time.time())}.json"))
        shutil.copy2(config_file, backup)

    existing = {item.get('name') for item in (current.get('providers') or [])}
    kept, added, replaced, skipped = list(current.get('providers') or []), [], [], []

    from . import oauth as _oauth

    def _sanitize(item: dict) -> dict:
        """Só os campos que pertencem ao config.json — nunca a api_key.

        O arquivo importado pode vir de outra máquina com `api_key` dentro; gravar
        isso em `config.json` colocaria o segredo em texto puro, fora do keyring.
        """
        clean = {
            'name': str(item['name']).strip(),
            'base_url': _oauth.safe_base_url(item['base_url']),
            'models': item.get('models') or [],
        }
        auth = item.get('auth')
        if isinstance(auth, dict) and auth:
            clean['auth'] = {k: v for k, v in auth.items()
                             if k in ('kind', 'source', 'client_id', 'token_url',
                                      'redirect_uri')}
        for key in ('protocol', 'env_key'):
            if item.get(key):
                clean[key] = item[key]
        return clean

    for item in providers:
        if not isinstance(item, dict) or not item.get('name') or not item.get('base_url'):
            skipped.append(str(item)[:40])
            continue
        try:
            clean = _sanitize(item)
        except Exception as exc:  # noqa: BLE001 - destino inválido não derruba a importação
            skipped.append(f"{item['name']}: {exc}")
            continue
        name = clean['name']
        if name in existing:
            if not args.force:
                skipped.append(name)
                continue
            # --force substitui no lugar: antes ele acrescentava outro registro com
            # o mesmo nome e a configuração ficava com dois provedores iguais.
            kept = [p for p in kept if p.get('name') != name]
            replaced.append(name)
        kept.append(clean)
        if name not in replaced:
            added.append(name)

    current['providers'] = kept
    if incoming.get('settings') and isinstance(incoming['settings'], dict):
        merged = dict(current.get('settings') or {})
        merged.update(incoming['settings'])
        current['settings'] = merged
    if incoming.get('targets') and isinstance(incoming['targets'], list):
        current['targets'] = incoming['targets']
    try:
        config.save(current)
    except OSError as exc:
        _emit({'ok': False, 'error': f'sem permissão para gravar a configuração: {exc}',
               'backup': backup}, args.json,
              ['erro: não foi possível gravar a configuração',
               'arquivo: ' + str(config._config_file())])
        return EXIT_BLOCKED

    payload = {'ok': True, 'added': added, 'replaced': replaced, 'skipped': skipped,
               'backup': backup, 'total': len(kept)}
    lines = [f"importados: {', '.join(added) or 'nenhum'}"]
    if replaced:
        lines.append(f"substituídos: {', '.join(replaced)}")
    lines.append(f"ignorados: {', '.join(skipped) or 'nenhum'}")
    if backup:
        lines.append('backup: ' + backup)
    lines.append('chaves de API continuam no keyring: recadastre as que faltarem')
    _emit(payload, args.json, lines)
    return EXIT_OK



# ── Configuração: exportar / importar (recuperação e migração) ──────────────



# ── Provedores: diagnóstico sem gastar cota ─────────────────────────────────


def cmd_providers_check(args) -> int:
    """Mostra, por provedor, se a credencial resolve e qual request seria enviado.

    Não faz chamada de inferência: apenas lê a configuração, carrega a sessão
    (sem renovar) e monta a URL. É o que responde "por que meu request falha?"
    antes de qualquer tentativa real.
    """
    from . import config, oauth

    providers = config.get_providers()
    if args.name:
        providers = [p for p in providers if p.get('name') == args.name]
        if not providers:
            _emit({'ok': False, 'error': f'provedor não encontrado: {args.name}'},
                  args.json, [])
            return EXIT_NOT_FOUND

    report = []
    lines = []
    for provider in providers:
        name = provider.get('name', '')
        entry = {'name': name, 'base_url': provider.get('base_url', ''),
                 'protocol': provider.get('protocol') or 'chat',
                 'auth': 'api_key', 'credential': 'unknown',
                 'models': len(provider.get('models') or []), 'request_url': ''}
        if oauth.is_oauth(provider):
            source_name = str((provider.get('auth') or {}).get('source', ''))
            entry['auth'] = f'oauth:{source_name}'
            try:
                source = oauth.get_source(source_name)
                token = source.load()
            except Exception as exc:  # noqa: BLE001
                entry['credential'] = f'erro: {type(exc).__name__}'
                token = None
            if token is None:
                entry['credential'] = 'ausente'
            elif getattr(token, 'expired', lambda: False)():
                entry['credential'] = 'expirada (renovação necessária)'
            else:
                entry['credential'] = 'válida'
        else:
            key = config.get_api_key(name) or ''
            env_key = provider.get('env_key') or ''
            if key:
                entry['credential'] = 'chave no keyring'
            elif env_key and os.environ.get(str(env_key)):
                entry['credential'] = f'variável {env_key}'
            else:
                entry['credential'] = 'ausente'
        base = str(provider.get('base_url') or '').rstrip('/')
        suffix = {'anthropic': '/messages', 'responses': '/responses'}.get(
            entry['protocol'], '/chat/completions')
        entry['request_url'] = base + suffix
        report.append(entry)
        lines.append(
            f"{name:14} {entry['protocol']:10} {entry['credential']:22} "
            f"modelos={entry['models']:2}  {entry['request_url']}")

    payload = {'ok': True, 'count': len(report), 'providers': report}
    _emit(payload, args.json, lines or ['nenhum provedor configurado'])
    return EXIT_OK



# ── R1: tokens de acesso ao proxy ───────────────────────────────────────────


def cmd_auth_status(args) -> int:
    from . import proxy_auth

    estado = proxy_auth.status()
    linhas = [
        f"exigida: {'sim' if estado['enforced'] else 'não (nenhum token ativo)'}",
        f"cofre: {estado['file']}",
    ]
    for item in estado['tokens']:
        linhas.append(
            f"  {item['name']:20} {item['state']:8} escopos={','.join(item['scopes'])} "
            f"criado={time.strftime('%Y-%m-%d', time.localtime(item['created_at']))}")
    _emit(estado, args.json, linhas)
    return EXIT_OK


def cmd_auth_create(args) -> int:
    from . import proxy_auth

    expira = None
    if args.days:
        if not 1 <= int(args.days) <= 365:
            _emit({'ok': False, 'error': 'validade precisa estar entre 1 e 365 dias'},
                  args.json, [])
            return EXIT_ERROR
        expira = time.time() + int(args.days) * 86400
    try:
        criado = proxy_auth.create(args.name, scopes=args.scope or None, expires_at=expira)
    except ValueError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [])
        return EXIT_ERROR
    linhas = [
        'token criado — guarde agora, não será mostrado de novo:',
        f"  {criado['secret']}",
        f"nome: {criado['token']['name']} · escopos: {','.join(criado['token']['scopes'])}",
        'uso: ANTHROPIC_API_KEY / OPENAI_API_KEY / X-Bridge-Token com esse valor',
    ]
    if expira:
        linhas.append('expira em ' + time.strftime('%Y-%m-%d', time.localtime(expira)))
    _emit({'ok': True, **criado}, args.json, linhas)
    return EXIT_OK


def cmd_auth_revoke(args) -> int:
    from . import proxy_auth

    if not proxy_auth.revoke(args.name):
        _emit({'ok': False, 'error': f'token não encontrado: {args.name}'}, args.json, [])
        return EXIT_NOT_FOUND
    _emit({'ok': True, 'revoked': args.name}, args.json, [f'revogado: {args.name}'])
    return EXIT_OK


def cmd_auth_rotate(args) -> int:
    from . import proxy_auth

    criado = proxy_auth.rotate(args.name, scopes=args.scope or None)
    linhas = [
        'token rotacionado — guarde agora:',
        f"  {criado['secret']}",
        f"nome: {criado['token']['name']}",
    ]
    _emit({'ok': True, **criado}, args.json, linhas)
    return EXIT_OK



# ── R2: resultados de tarefa (opt-in) ───────────────────────────────────────


def cmd_results_status(args) -> int:
    from . import task_results

    estado = task_results.status()
    linhas = [
        f"armazenamento: {'ligado' if estado['enabled'] else 'desligado'}",
        f"banco: {estado['db']}",
        f"retenção: {estado['settings']['retention_days']} dias · "
        f"cota: {estado['settings']['max_bytes']} bytes · "
        f"por item: {estado['settings']['max_item_bytes']} bytes",
        f"itens: {estado['counts']['total']} · bytes: {estado['counts']['bytes']} · "
        f"redigidos: {estado['counts']['redacted']}",
    ]
    _emit(estado, args.json, linhas)
    return EXIT_OK


def cmd_results_list(args) -> int:
    from . import task_results

    itens = task_results.listing()
    linhas = [f"{item['id']}  {item['agent']:10} {item['bytes']:>7} bytes  "
              f"job={item['job_id'][:16]}  redigido={'sim' if item['redacted'] else 'não'}"
              for item in itens] or ['nenhum resultado gravado']
    _emit({'ok': True, 'count': len(itens), 'items': itens}, args.json, linhas)
    return EXIT_OK


def cmd_results_show(args) -> int:
    from . import task_results

    try:
        dados = task_results.read(args.id)
    except task_results.NotFound:
        _emit({'ok': False, 'error': f'resultado não encontrado: {args.id}'}, args.json, [])
        return EXIT_NOT_FOUND
    except task_results.ResultsError as exc:
        _emit({'ok': False, 'error': str(exc), 'reason': exc.reason}, args.json, [])
        return EXIT_ERROR
    _emit(dados, args.json, [dados['content']])
    return EXIT_OK


def cmd_results_delete(args) -> int:
    from . import task_results

    if not args.id and not args.all and args.older_than is None:
        _emit({'ok': False, 'error': 'informe um id, --older-than DIAS ou --all'},
              args.json, ['informe um id, --older-than DIAS ou --all'])
        return EXIT_USAGE
    try:
        if args.all or args.older_than is not None:
            quantos = task_results.delete_batch(older_than_days=args.older_than,
                                               everything=args.all)
            payload = {'ok': True, 'deleted': quantos}
            linhas = [f'{quantos} resultado(s) excluído(s)']
        else:
            apagado = task_results.delete(args.id or '')
            payload = {'ok': apagado, 'deleted': 1 if apagado else 0}
            linhas = ['excluído' if apagado else 'nada a excluir']
    except task_results.ResultsError as exc:
        _emit({'ok': False, 'error': str(exc)}, args.json, [str(exc)])
        return EXIT_USAGE
    _emit(payload, args.json, linhas)
    return EXIT_OK


def cmd_results_export(args) -> int:
    from . import task_results

    try:
        dados = task_results.export(args.id)
    except task_results.NotFound:
        _emit({'ok': False, 'error': f'resultado não encontrado: {args.id}'}, args.json, [])
        return EXIT_NOT_FOUND
    if args.out:
        destino = Path(args.out)
        destino.write_text(json.dumps(dados, indent=2, ensure_ascii=False), encoding='utf-8')
        _emit({'ok': True, 'path': str(destino)}, getattr(args, 'json', False),
              [f'exportado para {destino}'])
        return EXIT_OK
    _emit(dados, getattr(args, 'json', True), [json.dumps(dados, ensure_ascii=False)])
    return EXIT_OK


def cmd_results_enable(args) -> int:
    from . import task_results

    valor = bool(args.on)
    if not task_results.set_enabled(valor):
        _emit({'ok': False, 'error': 'não foi possível alterar o config.json'}, args.json, [])
        return EXIT_ERROR
    _emit({'ok': True, 'enabled': valor}, args.json,
          [f"armazenamento de resultados {'ligado' if valor else 'desligado'}"])
    return EXIT_OK


def cmd_results_purge(args) -> int:
    from . import task_results

    quantos = task_results.purge_expired()
    _emit({'ok': True, 'purged': quantos}, args.json,
          [f'{quantos} resultado(s) fora da retenção removido(s)'])
    return EXIT_OK



# ── R3: plugin opcional para Claude Code ────────────────────────────────────


def cmd_plugin_status(args) -> int:
    from . import claude_plugin

    destino = claude_plugin.plugin_dir()
    instalado = (destino / '.claude-plugin' / 'plugin.json').is_file()
    linhas = [f"plugin: {destino}", f"instalado: {'sim' if instalado else 'não'}"]
    if instalado:
        try:
            manifesto = json.loads((destino / '.claude-plugin' / 'plugin.json')
                                   .read_text(encoding='utf-8'))
            linhas.append(f"versão: {manifesto.get('version')}")
        except (OSError, ValueError):
            linhas.append('manifesto ilegível')
    gate = claude_plugin.gate_config()
    linhas.append(f"gate: máximo {gate['max_iterations']} iterações, "
                  f"{gate['timeout_seconds']}s, {gate['budget_tokens']} tokens")
    _emit({'ok': True, 'path': str(destino), 'installed': instalado, 'gate': gate},
          args.json, linhas)
    return EXIT_OK


def cmd_plugin_build(args) -> int:
    from . import claude_plugin

    resultado = claude_plugin.build(Path(args.out), hooks=args.hooks,
                                    executable=args.executable)
    _emit(resultado, args.json,
          [f"plugin gerado em {resultado['path']} ({resultado['count']} comandos, "
           f"hooks: {'sim' if resultado['hooks'] else 'não'})"])
    return EXIT_OK


def cmd_plugin_install(args) -> int:
    from . import claude_plugin

    resultado = claude_plugin.install(Path(args.out) if args.out else None,
                                     hooks=args.hooks, force=args.force,
                                     executable=args.executable)
    if resultado.get('ok') is not True:
        _emit(resultado, args.json, [resultado.get('error', 'falha ao instalar')])
        return EXIT_ERROR
    _emit(resultado, args.json,
          [f"instalado em {resultado['path']} — reinicie o Claude Code para carregar"])
    return EXIT_OK


def cmd_plugin_uninstall(args) -> int:
    from . import claude_plugin

    resultado = claude_plugin.uninstall(Path(args.out) if args.out else None)
    if resultado.get('ok') is not True:
        _emit(resultado, args.json, [resultado.get('error', 'falha ao remover')])
        return EXIT_ERROR
    _emit(resultado, args.json,
          ['plugin removido' if resultado.get('removed') else
           f"nada a remover ({resultado.get('reason', '')})"])
    return EXIT_OK


def cmd_gate_check(args) -> int:
    from . import claude_plugin

    resultado = claude_plugin.gate_check(args.iteration, args.elapsed,
                                         args.tokens, args.findings)
    _emit(resultado, args.json,
          [f"gate: {resultado['decision']}"
           + (f" ({resultado['stop_reason']})" if resultado['stop_reason'] else '')])
    return EXIT_OK



# ── R4: matriz de capacidades por agente e versão ──────────────────────────


def cmd_agents_matrix(args) -> int:
    from . import agent_capabilities

    payload = agent_capabilities.matrix(force=args.force,
                                        only_installed=args.installed_only)
    if args.json:
        _emit(payload, True, [])
        return EXIT_OK
    linhas = ['agente      versão                adaptadores      launch  capacidades']
    for linha in agent_capabilities.summary_rows(payload):
        linhas.append(f"{linha['agent']:11} {str(linha['version'])[:20]:20} "
                      f"{linha['adapters']:16} {linha['launch']:6}  {linha['capabilities']}")
    linhas.append(f"total={payload['counts']['total']} "
                  f"instalados={payload['counts']['installed']} "
                  f"com_launch={payload['counts']['with_launch']} "
                  f"com_adaptador={payload['counts']['with_adapters']}")
    _emit(payload, False, linhas)
    return EXIT_OK


# ── R5: homologação por agente ──────────────────────────────────────────────


def cmd_homologate_run(args) -> int:
    from . import homologation

    agentes = args.agent or None
    payload = homologation.run(agentes, allow_cost=bool(args.allow_cost))
    if args.out:
        escrito = homologation.write_report(payload, Path(args.out))
        payload['report'] = escrito
    if args.json:
        _emit(payload, True, [])
        return EXIT_OK
    linhas = homologation.markdown_rows(payload)
    linhas.append(f"testados={payload['counts']['tested']} "
                  f"homologados={payload['counts']['homologated']} "
                  f"bloqueados={payload['counts']['blocked']} "
                  f"sem_adaptador={payload['counts']['not_run']} "
                  f"nao_instalados={payload['counts']['not_installed']}")
    if args.out:
        linhas.append(f"relatório: {args.out}")
    _emit(payload, False, linhas)
    return EXIT_OK


def cmd_plugin_validate(args) -> int:
    from . import claude_plugin

    resultado = claude_plugin.validate(Path(args.out) if args.out else None)
    linhas = [f"validação do plugin: {resultado['state']}"]
    if resultado.get('errors'):
        linhas += [f"  {erro}" for erro in resultado['errors']]
    if resultado.get('reason'):
        linhas.append('  ' + resultado['reason'])
    _emit(resultado, args.json, linhas)
    return EXIT_OK if resultado['state'] == 'PASS' else (
        EXIT_ERROR if resultado['state'] == 'FAIL' else EXIT_OK)


def cmd_sessions_kinds(args) -> int:
    from . import session_kinds

    if args.agent:
        payload = session_kinds.for_agent(args.agent)
        linhas = [f"{payload['agent']}: " + ', '.join(payload['available'])]
        if not payload['native_resume']:
            linhas.append('retomada nativa: não — ' + payload['native_reason'])
        _emit(payload, args.json, linhas)
        return EXIT_OK
    payload = session_kinds.kinds()
    _emit(payload, args.json, session_kinds.describe(payload))
    return EXIT_OK

def main(argv=None) -> int:
    _force_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, 'command', None):
        from entry import main as desktop_main
        desktop_main()
        return EXIT_OK
    return args.func(args)


if __name__ == '__main__':
    raise SystemExit(main())
