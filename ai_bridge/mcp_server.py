"""Servidor MCP stdio do AI Bridge (F4).

Usa o SDK oficial (`mcp>=2`, `MCPServer`). Transporte **stdio** por padrão:
stdout é exclusivamente protocolo; qualquer log vai para stderr.

Política das ferramentas (V4):

* prefixo ``bridge_`` e nomes estáveis;
* **somente leitura por padrão** — descobrir, listar e consultar estado;
* ``bridge_submit_job`` existe mas **recusa** enquanto a execução está
  desligada (`EXECUTION_ENABLED=False`): autorização humana não vem de texto
  de modelo;
* nenhuma ferramenta aceita shell, caminho arbitrário ou comando livre.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .adapters import execution  # noqa: F401  (contrato de execução)

SCHEMA = 'ai_bridge.mcp/v1'
DEFAULT_DB_ENV = 'AI_BRIDGE_JOBS_DB'

# Fonte única para o painel da UI e para o contrato de ferramentas.
TOOLS = (
    {'name': 'bridge_health', 'kind': 'read',
     'description': 'Saúde do AI Bridge (sem segredos).'},
    {'name': 'bridge_list_agents', 'kind': 'read',
     'description': 'Agentes de código descobertos nesta máquina.'},
    {'name': 'bridge_agent_capabilities', 'kind': 'read',
     'description': 'Lê o --help da CLI instalada e reporta flags observadas.'},
    {'name': 'bridge_jobs_list', 'kind': 'read',
     'description': 'Lista jobs da fila persistente.'},
    {'name': 'bridge_job_status', 'kind': 'read',
     'description': 'Estado de um job pelo id.'},
    {'name': 'bridge_job_result', 'kind': 'read',
     'description': 'Resultado do job; a saída não é persistida por política.'},
    {'name': 'bridge_job_cancel', 'kind': 'mutate',
     'description': 'Pede cancelamento de um job existente.'},
    {'name': 'bridge_submit_job', 'kind': 'mutate',
     'description': 'Submete um job; bloqueado enquanto a execução está desligada.'},
    # R2: resultados opcionais. Só existem quando o usuário ligou o armazenamento.
    {'name': 'bridge_results_list', 'kind': 'read',
     'description': 'Lista metadados dos resultados guardados (sem conteúdo).'},
    {'name': 'bridge_result_get', 'kind': 'read',
     'description': 'Conteúdo de um resultado guardado, com redação aplicada.'},
    {'name': 'bridge_result_delete', 'kind': 'mutate',
     'description': 'Exclui um resultado guardado pelo id.'},
)


def jobs_db_path() -> Path:
    from .agent_jobs import default_db_path
    return default_db_path()


def _store():
    from .agent_jobs import JobStore
    return JobStore(jobs_db_path())


def _enabled() -> bool:
    from . import runtime
    return runtime.execution_enabled()


def _log(message: str) -> None:
    """Diagnóstico vai para stderr: stdout é do protocolo."""
    print(message, file=sys.stderr, flush=True)


def sdk_status() -> dict:
    """Presença e versão do SDK do MCP, sem importar o pacote."""
    import importlib.util

    try:
        spec = importlib.util.find_spec('mcp')
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return {'available': False, 'version': ''}
    version = ''
    try:
        from importlib.metadata import version as _version

        version = _version('mcp')
    except Exception:  # noqa: BLE001 - versão é informativa
        version = ''
    return {'available': True, 'version': version}


def catalog() -> dict:
    """Descrição do servidor embutido para a UI. Não abre transporte."""
    from . import runtime

    status = sdk_status()
    return {
        'ok': True,
        'schema': SCHEMA,
        'transport': 'stdio',
        'command': 'ai-bridge mcp serve',
        'install_hint': '' if status['available'] else 'pip install "dz23aibridge[mcp]"',
        'sdk': status,
        'execution_enabled': runtime.execution_enabled(),
        'tools': [dict(tool) for tool in TOOLS],
        'read_only_by_default': True,
    }


# ─── Handlers das ferramentas ─────────────────────────────────────────────
# Funções de módulo (não closures) para serem testáveis sem SDK e sem subprocesso.

def bridge_health() -> dict:
    from . import version

    return {
        'ok': True,
        'schema': SCHEMA,
        'app': version.APP_NAME,
        'version': version.APP_VERSION,
        'platform': sys.platform,
        'execution_enabled': _enabled(),
        'jobs_db': str(jobs_db_path()),
        'jobs_db_exists': jobs_db_path().exists(),
    }


def bridge_list_agents(refresh: bool = False) -> dict:
    from . import agent_registry

    discovery = agent_registry.discover(force=bool(refresh))
    return {
        'ok': True,
        'schema': discovery['schema'],
        'counts': discovery['counts'],
        'execution_enabled': discovery['execution_enabled'],
        'agents': [
            {'id': a['id'], 'label': a['label'], 'state': a['state'],
             'installed': a['installed'], 'version': a['version'],
             'version_status': a['version_status'],
             'via': (a.get('launch') or {}).get('via')}
            for a in discovery['agents']
        ],
    }


def bridge_agent_capabilities(agent_id: str) -> dict:
    from . import agent_registry

    return agent_registry.probe_capabilities(str(agent_id))


def bridge_jobs_list(state: str | None = None, limit: int = 50) -> dict:
    try:
        wanted = int(limit)
    except (TypeError, ValueError):
        return {'ok': False, 'error': f'limite inválido: {limit!r}'}
    jobs = _store().list(state=state, limit=max(1, min(wanted, 200)))
    return {'ok': True, 'count': len(jobs), 'execution_enabled': False, 'jobs': jobs}


def bridge_job_status(job_id: str) -> dict:
    try:
        return {'ok': True, 'job': _store().get(str(job_id))}
    except KeyError:
        return {'ok': False, 'error': 'job não encontrado', 'id': str(job_id)}


def bridge_job_result(job_id: str) -> dict:
    try:
        job = _store().get(str(job_id))
    except KeyError:
        return {'ok': False, 'error': 'job não encontrado', 'id': str(job_id)}
    return {'ok': True, 'id': job['id'], 'state': job['state'],
            'output_retained': False,
            'note': 'saída não é persistida por padrão; reenvie o job'}


def bridge_job_cancel(job_id: str) -> dict:
    store = _store()
    try:
        job = store.get(str(job_id))
    except KeyError:
        return {'ok': False, 'error': 'job não encontrado', 'id': str(job_id)}
    try:
        return {'ok': True, 'id': job['id'], 'state': store.cancel(str(job_id))}
    except ValueError as exc:
        return {'ok': False, 'id': job['id'], 'state': job['state'], 'error': str(exc)}


def bridge_submit_job(agent: str, prompt: str, mode: str = 'delegate',
                      workspace: str = '') -> dict:
    from . import runtime

    # Autorização não pode vir de conteúdo controlado por modelo: a política é
    # um arquivo criado pelo humano e a aprovação é sempre explícita.
    return runtime.submit(agent, mode, workspace, prompt, approved=False)


def bridge_results_list(limit: int = 20) -> dict:
    from . import task_results

    try:
        wanted = int(limit)
    except (TypeError, ValueError):
        return {'ok': False, 'error': f'limite inválido: {limit!r}'}
    if not task_results.enabled():
        return {'ok': False, 'error': 'armazenamento de resultados está desligado',
                'enabled': False}
    itens = task_results.listing()[:max(1, min(wanted, 100))]
    return {'ok': True, 'count': len(itens), 'enabled': True, 'items': itens}


def bridge_result_get(result_id: str) -> dict:
    from . import task_results

    if not task_results.enabled():
        return {'ok': False, 'error': 'armazenamento de resultados está desligado',
                'enabled': False}
    try:
        dados = task_results.read(str(result_id))
    except task_results.NotFound:
        return {'ok': False, 'error': 'resultado não encontrado', 'id': str(result_id)}
    except task_results.ResultsError as exc:
        return {'ok': False, 'error': str(exc), 'reason': exc.reason}
    return {'ok': True, 'result': dados}


def bridge_result_delete(result_id: str) -> dict:
    from . import task_results

    apagado = task_results.delete(str(result_id))
    return {'ok': apagado, 'deleted': 1 if apagado else 0}


HANDLERS = {
    'bridge_health': bridge_health,
    'bridge_list_agents': bridge_list_agents,
    'bridge_agent_capabilities': bridge_agent_capabilities,
    'bridge_jobs_list': bridge_jobs_list,
    'bridge_job_status': bridge_job_status,
    'bridge_job_result': bridge_job_result,
    'bridge_job_cancel': bridge_job_cancel,
    'bridge_submit_job': bridge_submit_job,
    'bridge_results_list': bridge_results_list,
    'bridge_result_get': bridge_result_get,
    'bridge_result_delete': bridge_result_delete,
}


def build_server():
    """Cria o servidor com as ferramentas registradas."""
    from mcp.server.mcpserver import MCPServer

    from . import version as version_mod

    server = MCPServer(
        name='ai-bridge',
        version=version_mod.APP_VERSION,
        instructions=(
            'Gateway local de IA. Ferramentas bridge_* são somente leitura por '
            'padrão; execução de agentes está desligada nesta versão.'
        ),
    )
    for tool in TOOLS:
        handler = HANDLERS.get(tool['name'])
        if handler is None:  # pragma: no cover - catálogo e handlers andam juntos
            continue
        server.add_tool(handler, name=tool['name'], description=tool['description'])
    return server


def main(argv=None) -> int:
    """`ai-bridge mcp serve` sem argumentos."""
    try:
        server = build_server()
    except ModuleNotFoundError:
        print('SDK do MCP ausente: instale com `pip install "dz23aibridge[mcp]"`',
              file=sys.stderr)
        return 4
    _log(json.dumps({'event': 'mcp_stdio_start', 'schema': SCHEMA}))
    server.run('stdio')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
