"""R5 — homologação: nada vira HOMOLOGATED sem execução real."""
import json

import pytest

from ai_bridge import homologation as hm


@pytest.fixture
def registro(monkeypatch):
    """Agentes falsos: um com adaptador e um sem."""
    from ai_bridge import agent_registry

    payload = {'agents': [
        {'id': 'codex', 'installed': True, 'version': '1.0', 'path': None},
        {'id': 'gemini', 'installed': True, 'version': '0.71.1', 'path': None},
        {'id': 'grok', 'installed': False, 'version': None},
    ], 'counts': {}}
    monkeypatch.setattr(agent_registry, 'discover', lambda force=False: payload)
    return payload


def test_without_adapter_is_not_run_not_unsupported(registro, monkeypatch):
    def plano(agent):
        if agent == 'codex':
            return {'ok': True, 'modes': ['delegate']}
        return {'ok': False, 'unsupported': True, 'modes': [],
                'reason': 'sem adaptador de execução implementado'}

    monkeypatch.setattr(hm, '_plan_state', plano)
    monkeypatch.setattr(hm, '_execution_state',
                        lambda agent, mode, allow: {'attempted': False,
                                                    'state': hm.STATE_BLOCKED,
                                                    'reason': 'política'})
    payload = hm.run()
    estados = {linha['agent']: linha['state'] for linha in payload['agents']}
    assert estados['gemini'] == hm.STATE_NOT_RUN
    assert payload['counts']['not_run'] == 1


def test_blocked_execution_is_not_homologated(registro, monkeypatch):
    from ai_bridge.adapters import execution

    monkeypatch.setattr(execution, 'supported_modes', lambda agent: (('delegate',)
                                                                   if agent == 'codex' else ()))
    monkeypatch.setattr(hm, '_plan_state', lambda agent: {'ok': True, 'modes': ['delegate']})
    monkeypatch.setattr(hm, '_execution_state',
                        lambda agent, mode, allow: {'attempted': False,
                                                    'state': hm.STATE_BLOCKED,
                                                    'reason': 'aprovação humana obrigatória'})
    payload = hm.run()
    codex = next(linha for linha in payload['agents'] if linha['agent'] == 'codex')
    assert codex['homologated'] is False
    assert codex['state'] == hm.STATE_BLOCKED
    assert payload['counts']['homologated'] == 0


def test_only_installed_agents_are_tested(registro, monkeypatch):
    from ai_bridge.adapters import execution

    monkeypatch.setattr(execution, 'supported_modes', lambda agent: ())
    monkeypatch.setattr(hm, '_execution_state', lambda *a, **k: {'state': hm.STATE_BLOCKED})
    payload = hm.run()
    assert [linha['agent'] for linha in payload['agents']] == ['codex', 'gemini']
    assert payload['not_installed'] == ['grok']


def test_submit_is_never_approved_without_allow_cost(registro, monkeypatch):
    chamadas = []

    def submit(agent, mode, workspace, prompt, approved=False, **kwargs):
        chamadas.append(approved)
        return {'ok': False, 'blocked': True, 'reason': 'aprovação humana explícita é obrigatória'}

    from ai_bridge import runtime

    monkeypatch.setattr(runtime, 'submit', submit)
    hm._execution_state('codex', 'delegate', allow_cost=False)
    assert chamadas == [False]


def test_allow_cost_still_reports_failure_honestly(registro, monkeypatch):
    from ai_bridge import runtime

    monkeypatch.setattr(runtime, 'submit',
                        lambda *a, **k: {'ok': False, 'error': 'host recusou'})
    resultado = hm._execution_state('codex', 'delegate', allow_cost=True)
    assert resultado['state'] == hm.STATE_BLOCKED
    assert resultado['attempted'] is True
    assert 'host recusou' in resultado['reason']


def test_binary_digest_handles_missing_file(tmp_path):
    arquivo = tmp_path / 'bin'
    arquivo.write_bytes(b'conteudo-do-binario')
    ok = hm.binary_digest(str(arquivo))
    assert ok['sha256'] and ok['bytes'] == len(b'conteudo-do-binario')

    vazio = hm.binary_digest(str(tmp_path / 'nao-existe'))
    assert vazio['sha256'] == ''
    assert vazio['bytes'] == 0


def test_report_is_written_and_markdown_has_one_row_per_agent(registro, monkeypatch, tmp_path):
    from ai_bridge.adapters import execution

    monkeypatch.setattr(execution, 'supported_modes', lambda agent: ())
    monkeypatch.setattr(hm, '_execution_state',
                        lambda *a, **k: {'state': hm.STATE_BLOCKED, 'reason': 'política'})
    payload = hm.run()
    destino = tmp_path / 'relatorio.json'
    escrito = hm.write_report(payload, destino)
    assert escrito['ok'] is True
    assert json.loads(destino.read_text(encoding='utf-8'))['schema'] == hm.SCHEMA

    linhas = hm.markdown_rows(payload)
    assert len(linhas) == 2 + len(payload['agents'])
    assert any('codex' in linha for linha in linhas)
