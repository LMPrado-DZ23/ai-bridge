"""Handlers do MCP testados em processo (sem SDK e sem subprocesso)."""
import pytest

from ai_bridge import mcp_server
from ai_bridge.agent_jobs import JobStore


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv('AI_BRIDGE_JOBS_DB', str(tmp_path / 'jobs.db'))
    return tmp_path / 'jobs.db'


def test_health_reports_no_secrets_and_execution_off():
    payload = mcp_server.bridge_health()
    assert payload['ok'] is True
    assert payload['schema'] == mcp_server.SCHEMA
    assert payload['execution_enabled'] is False
    assert 'token' not in str(payload).lower()


def test_list_agents_shape_matches_discovery():
    payload = mcp_server.bridge_list_agents()
    assert payload['ok'] is True
    assert payload['counts']['total'] == len(payload['agents'])
    for agent in payload['agents']:
        assert 'launch' not in agent          # argv/script não vaza pelo MCP


def test_agent_capabilities_rejects_unknown_agent():
    payload = mcp_server.bridge_agent_capabilities('nao-existe')
    assert payload['ok'] is False
    assert 'desconhecido' in payload['error']


def test_jobs_list_starts_empty():
    payload = mcp_server.bridge_jobs_list()
    assert payload['ok'] is True
    assert payload['count'] == 0


def test_job_status_missing_is_reported():
    payload = mcp_server.bridge_job_status('nao-existe')
    assert payload['ok'] is False


def test_job_result_never_claims_output():
    isolated = JobStore(mcp_server.jobs_db_path())
    job = isolated.create('codex')
    payload = mcp_server.bridge_job_result(job)
    assert payload['ok'] is True
    assert payload['output_retained'] is False


def test_job_cancel_queued_then_second_attempt_fails():
    store = JobStore(mcp_server.jobs_db_path())
    job = store.create('codex')
    first = mcp_server.bridge_job_cancel(job)
    assert first == {'ok': True, 'id': job, 'state': 'cancelled'}
    second = mcp_server.bridge_job_cancel(job)
    assert second['ok'] is False


def test_job_cancel_missing_is_reported():
    assert mcp_server.bridge_job_cancel('nao-existe')['ok'] is False


def test_submit_is_blocked_without_policy():
    payload = mcp_server.bridge_submit_job('codex', 'revise', 'delegate', '.')
    assert payload['ok'] is False
    assert payload['blocked'] is True
    assert payload['execution_enabled'] is False


def test_every_catalogued_tool_has_a_handler():
    """Catálogo e handlers não podem divergir."""
    assert set(mcp_server.HANDLERS) == {tool['name'] for tool in mcp_server.TOOLS}


def test_catalog_lists_handlers_with_kind():
    catalog = mcp_server.catalog()
    assert {tool['name'] for tool in catalog['tools']} == set(mcp_server.HANDLERS)
    kinds = {tool['kind'] for tool in catalog['tools']}
    assert kinds <= {'read', 'mutate'}
    # 3 mutações desde o R2: submit_job, cancel e result_delete.
    assert sum(1 for tool in catalog['tools'] if tool['kind'] == 'mutate') == 3


def test_build_server_registers_every_catalogued_tool():
    """O servidor real (SDK) precisa registrar exatamente o catálogo."""
    import asyncio
    import inspect

    pytest.importorskip('mcp', reason='SDK MCP não instalado')
    server = mcp_server.build_server()
    listed = server.list_tools
    tools = asyncio.run(server.list_tools()) if inspect.iscoroutinefunction(listed) \
        else server.list_tools()
    names = {tool.name for tool in tools}
    assert names == {tool['name'] for tool in mcp_server.TOOLS}


@pytest.mark.parametrize('bad', ['muitos', None, ''])
def test_jobs_list_rejects_non_numeric_limit(bad):
    """Entrada vinda de modelo: erro claro em vez de exceção no servidor."""
    payload = mcp_server.bridge_jobs_list(limit=bad)
    assert payload['ok'] is False
    assert 'limite' in payload['error']


def test_jobs_list_clamps_large_limit():
    assert mcp_server.bridge_jobs_list(limit=10_000)['ok'] is True


def test_main_without_the_sdk_exits_4_with_an_install_hint(monkeypatch, capsys):
    """Sem o extra [mcp] a CLI não pode explodir: exit 4 e a dica."""
    from ai_bridge import mcp_server

    def missing(*_args, **_kwargs):
        raise ModuleNotFoundError("No module named 'mcp'")

    monkeypatch.setattr(mcp_server, 'build_server', missing)
    assert mcp_server.main([]) == 4
    captured = capsys.readouterr()
    assert 'dz23aibridge[mcp]' in captured.err
    assert 'Traceback' not in captured.err
