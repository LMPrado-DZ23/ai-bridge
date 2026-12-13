"""Interoperabilidade MCP por stdio com o SDK oficial (F4).

O teste sobe o servidor como processo filho e fala o protocolo com o **cliente
do SDK** (`mcp.ClientSession`) — não é simulador.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOOLS = {
    'bridge_health', 'bridge_list_agents', 'bridge_agent_capabilities',
    'bridge_jobs_list', 'bridge_job_status', 'bridge_job_result',
    'bridge_job_cancel', 'bridge_submit_job',
}


def _payload(result) -> dict:
    """Extrai o dict devolvido pela ferramenta, seja estruturado ou texto."""
    structured = getattr(result, 'structuredContent', None)
    if isinstance(structured, dict) and structured:
        return structured
    for content in getattr(result, 'content', []) or []:
        text = getattr(content, 'text', None)
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                continue
    return {}


def test_mcp_stdio_interop(tmp_path):
    pytest.importorskip('mcp', reason='SDK MCP não instalado neste ambiente')
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = dict(os.environ)
    env['PYTHONPATH'] = str(ROOT)
    env['AI_BRIDGE_JOBS_DB'] = str(tmp_path / 'jobs.db')

    params = StdioServerParameters(
        command=sys.executable,
        args=['-m', 'ai_bridge.mcp_server'],
        env=env,
        cwd=str(ROOT),
    )

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                tools = await session.list_tools()
                health = await session.call_tool('bridge_health', {})
                agents = await session.call_tool('bridge_list_agents', {})
                submit = await session.call_tool('bridge_submit_job', {
                    'agent': 'codex', 'prompt': 'revise', 'mode': 'delegate',
                    'workspace': str(tmp_path)})
                return init, tools, health, agents, submit

    async def bounded():
        return await asyncio.wait_for(scenario(), timeout=150)

    init, tools, health, agents, submit = asyncio.run(bounded())

    # initialize negociado: nome e versão do servidor chegaram ao cliente
    server_info = getattr(init, 'server_info', None) or getattr(init, 'serverInfo', None)
    assert server_info is not None
    assert getattr(server_info, 'name', '') == 'ai-bridge'
    assert getattr(init, 'protocol_version', None) or getattr(init, 'protocolVersion', None)

    names = {tool.name for tool in tools.tools}
    assert EXPECTED_TOOLS <= names
    assert all(name.startswith('bridge_') for name in names)

    health_payload = _payload(health)
    assert health_payload['ok'] is True
    assert health_payload['execution_enabled'] is False

    agents_payload = _payload(agents)
    assert agents_payload['schema'] == 'ai_bridge.agents/v1'
    assert agents_payload['counts']['total'] == len(agents_payload['agents'])

    submit_payload = _payload(submit)
    assert submit_payload['ok'] is False
    assert submit_payload['blocked'] is True
    assert submit_payload['execution_enabled'] is False


def test_server_speaks_only_protocol_on_stdout(tmp_path):
    """stdout é exclusivamente protocolo; log vai para stderr."""
    pytest.importorskip('mcp', reason='SDK MCP não instalado')
    env = dict(os.environ, PYTHONPATH=str(ROOT),
               AI_BRIDGE_JOBS_DB=str(tmp_path / 'jobs.db'))
    process = subprocess.Popen([sys.executable, '-m', 'ai_bridge.mcp_server'],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=env, cwd=str(ROOT),
                               text=True, encoding='utf-8', errors='replace')
    try:
        request = json.dumps({
            'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
            'params': {'protocolVersion': '2025-06-18', 'capabilities': {},
                       'clientInfo': {'name': 'interop-test', 'version': '1.0'}},
        }) + '\n'
        process.stdin.write(request)
        process.stdin.flush()
        deadline = time.time() + 30
        first = ''
        while time.time() < deadline:
            first = process.stdout.readline()
            if first:
                break
        assert first.strip(), 'servidor não respondeu no stdout'
        payload = json.loads(first)
        assert payload['jsonrpc'] == '2.0'
        assert payload['id'] == 1
        assert 'result' in payload
    finally:
        process.kill()
        process.wait(timeout=10)


def test_mcp_results_tools_round_trip_through_the_protocol(tmp_path):
    """As ferramentas de resultado, chamadas como o host chama (tools/call), não só em Python."""
    pytest.importorskip('mcp', reason='SDK MCP não instalado neste ambiente')
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = dict(os.environ)
    env['PYTHONPATH'] = str(ROOT)
    env['AI_BRIDGE_JOBS_DB'] = str(tmp_path / 'jobs.db')
    env['AI_BRIDGE_RESULTS_DB'] = str(tmp_path / 'results.db')
    env['AI_BRIDGE_RESULTS_KEY'] = str(tmp_path / 'results.key')
    env['AI_BRIDGE_CONFIG'] = str(tmp_path / 'config.json')

    params = StdioServerParameters(command=sys.executable,
                                   args=['-m', 'ai_bridge.mcp_server'],
                                   env=env, cwd=str(ROOT))

    async def scenario():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                desligado = await session.call_tool('bridge_results_list', {})
                inexistente = await session.call_tool('bridge_result_get',
                                                      {'result_id': 'nao-existe'})
                apagar = await session.call_tool('bridge_result_delete',
                                                 {'result_id': 'nao-existe'})
                return tools, desligado, inexistente, apagar

    async def bounded():
        return await asyncio.wait_for(scenario(), timeout=150)

    tools, desligado, inexistente, apagar = asyncio.run(bounded())

    nomes = {tool.name for tool in tools.tools}
    assert {'bridge_results_list', 'bridge_result_get', 'bridge_result_delete'} <= nomes

    # armazenamento desligado por padrão: recusa explícita, não lista vazia silenciosa
    payload = json.loads(desligado.content[0].text)
    assert payload['ok'] is False
    assert payload['enabled'] is False

    assert json.loads(inexistente.content[0].text)['ok'] is False
    assert json.loads(apagar.content[0].text)['ok'] is False
