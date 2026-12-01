"""R4 — matriz de capacidades: só o que foi observado no help conta."""
import json

import pytest

from ai_bridge import agent_capabilities as ac

HELP_GEMINI = """Usage: gemini [options]
  -p, --prompt <text>   non-interactive prompt
  --model <name>        model to use
  --output-format json  print json
"""
HELP_SEM_FLAGS = """Usage: alguma-coisa
  Faz algo interativo, sem flags documentadas.
"""


def test_parse_flags_does_not_invent():
    assert ac.parse_flags(HELP_GEMINI) == {'-p', '--prompt', '--model', '--output-format'}
    assert ac.parse_flags('') == set()
    # texto solto não vira flag
    assert ac.parse_flags('use -p para rodar') == {'-p'}


def test_capabilities_come_only_from_help():
    caps = ac.capabilities_from_help(HELP_GEMINI)
    assert caps == {'prompt_flag': True, 'model_flag': True, 'output_format': True}

    assert ac.capabilities_from_help(HELP_SEM_FLAGS) == {}


def test_non_interactive_needs_evidence_of_confirmation():
    """`-y` só conta quando o help fala de confirmação."""
    com_confirmacao = '  -y, --yes   assume yes to all confirmation prompts'
    sem_confirmacao = '  -y   short flag'
    assert ac.capabilities_from_help(com_confirmacao).get('non_interactive') is True
    assert 'non_interactive' not in ac.capabilities_from_help(sem_confirmacao)


def test_probe_returns_unavailable_without_binary():
    resultado = ac.probe('gemini', None)
    assert resultado['observed'] is False
    assert 'binário' in resultado['reason']


def test_matrix_separates_launch_from_adapters(monkeypatch, tmp_path):
    monkeypatch.setenv(ac.CACHE_ENV, str(tmp_path / 'caps.json'))
    payload = {
        'agents': [
            {'id': 'codex', 'installed': True, 'state': 'discovered', 'version': '1.0',
             'path': None},
            {'id': 'opencode', 'installed': True, 'state': 'discovered',
             'version': '1.19.6', 'path': None},
            {'id': 'grok', 'installed': False, 'state': 'not_found', 'version': None},
        ],
        'counts': {'total': 3, 'discovered': 2},
    }
    from ai_bridge import agent_registry

    monkeypatch.setattr(agent_registry, 'discover', lambda force=False: payload)

    resultado = ac.matrix(force=True)
    por_id = {item['agent']: item for item in resultado['agents']}

    # codex tem adaptador e lançamento; opencode só lançamento; grok nada
    assert por_id['codex']['adapters'] == ['delegate', 'review']
    assert por_id['codex']['launch'] is not None
    assert por_id['opencode']['adapters'] == []
    assert por_id['opencode']['launch'] is not None
    assert por_id['grok']['launch'] is None
    assert por_id['grok']['installed'] is False

    assert resultado['counts']['with_launch'] == 2
    assert resultado['counts']['with_adapters'] == 1
    assert resultado['schema'] == ac.SCHEMA


def test_matrix_marks_probe_unavailable_instead_of_guessing(monkeypatch, tmp_path):
    monkeypatch.setenv(ac.CACHE_ENV, str(tmp_path / 'caps.json'))
    payload = {'agents': [{'id': 'gemini', 'installed': True, 'state': 'discovered',
                           'version': '0.71.1', 'path': 'C:/nao/existe'}], 'counts': {}}
    from ai_bridge import agent_registry

    monkeypatch.setattr(agent_registry, 'discover', lambda force=False: payload)

    resultado = ac.matrix(force=True)
    linha = resultado['agents'][0]
    assert linha['probe'] in ('unavailable', 'observed')
    if linha['probe'] == 'unavailable':
        assert linha['capabilities'] == {}


def test_cache_is_reused_and_keyed_by_version(monkeypatch, tmp_path):
    cache = tmp_path / 'caps.json'
    monkeypatch.setenv(ac.CACHE_ENV, str(cache))
    cache.write_text(json.dumps({'gemini': {'version': '0.71.1', 'at': 9e12,
                                            'capabilities': {'prompt_flag': True}}}),
                     encoding='utf-8')
    payload = {'agents': [{'id': 'gemini', 'installed': True, 'state': 'discovered',
                           'version': '0.71.1', 'path': None}], 'counts': {}}
    from ai_bridge import agent_registry

    monkeypatch.setattr(agent_registry, 'discover', lambda force=False: payload)

    resultado = ac.matrix()
    linha = resultado['agents'][0]
    assert linha['probe'] == 'cache'
    assert linha['capabilities'] == {'prompt_flag': True}


def test_summary_rows_are_ready_for_the_cli():
    payload = {'agents': [{'agent': 'codex', 'version': '1', 'installed': True,
                           'adapters': ['delegate'], 'launch': ['codex', 'exec'],
                           'capabilities': {'prompt_flag': True, 'stdin': False}}]}
    linhas = ac.summary_rows(payload)
    assert linhas[0]['adapters'] == 'delegate'
    assert linhas[0]['capabilities'] == 'prompt_flag'
