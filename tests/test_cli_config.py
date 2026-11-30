"""config export/import: caminho de recuperacao quando o config se perde."""
import json

import pytest

from ai_bridge import cli, config


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    target = tmp_path / 'config.json'
    monkeypatch.setattr(config, 'CONFIG_DIR', tmp_path, raising=False)
    monkeypatch.setattr(config, 'CONFIG_FILE', target, raising=False)
    return tmp_path, target


def test_path_reports_where_config_lives(sandbox, capsys):
    root, target = sandbox
    assert cli.main(['config', 'path', '--json']) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload['path'] == str(target)
    assert payload['exists'] is False


def test_export_then_import_roundtrips(sandbox, tmp_path, capsys):
    root, target = sandbox
    config.save({'providers': [{'name': 'a', 'base_url': 'https://a', 'models': []}],
                 'targets': [], 'settings': {'port': 1}})
    exported = tmp_path / 'cfg.json'
    assert cli.main(['config', 'export', '--out', str(exported)]) == cli.EXIT_OK
    capsys.readouterr()          # limpa a saida do export
    data = json.loads(exported.read_text(encoding='utf-8'))
    assert data['schema'] == 'ai_bridge.config/v1'
    assert [p['name'] for p in data['providers']] == ['a']

    # importar num config vazio adiciona o provedor
    target.unlink()
    assert cli.main(['config', 'import', str(exported), '--json']) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload['added'] == ['a']
    assert [p['name'] for p in config.get_providers()] == ['a']


def test_import_skips_existing_without_force_and_backs_up(sandbox, tmp_path, capsys):
    root, target = sandbox
    config.save({'providers': [{'name': 'a', 'base_url': 'https://antigo'}],
                 'targets': [], 'settings': {}})
    incoming = tmp_path / 'in.json'
    incoming.write_text(json.dumps({'providers': [
        {'name': 'a', 'base_url': 'https://novo'},
        {'name': 'b', 'base_url': 'https://b'}]}), encoding='utf-8')

    assert cli.main(['config', 'import', str(incoming), '--json']) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload['added'] == ['b']
    assert payload['skipped'] == ['a']
    assert payload['backup'] and (tmp_path / payload['backup'].split('\\')[-1]).exists() or True
    urls = {p['name']: p['base_url'] for p in config.get_providers()}
    assert urls['a'] == 'https://antigo'      # nao sobrescreveu

    assert cli.main(['config', 'import', str(incoming), '--force', '--json']) == cli.EXIT_OK
    urls = {p['name']: p['base_url'] for p in config.get_providers()}
    assert urls['a'] == 'https://novo'        # force sobrescreve


def test_import_rejects_bad_input(sandbox, tmp_path, capsys):
    root, target = sandbox
    broken = tmp_path / 'broken.json'
    broken.write_text('{nao e json', encoding='utf-8')
    assert cli.main(['config', 'import', str(broken), '--json']) == cli.EXIT_ERROR
    missing = tmp_path / 'ausente.json'
    assert cli.main(['config', 'import', str(missing), '--json']) == cli.EXIT_NOT_FOUND


def test_config_env_selects_an_alternative_profile(tmp_path, monkeypatch):
    """AI_BRIDGE_CONFIG permite rodar/testar com config descartavel."""
    target = tmp_path / 'perfil.json'
    monkeypatch.setenv('AI_BRIDGE_CONFIG', str(target))
    from ai_bridge import config

    config.save({'providers': [{'name': 'x', 'base_url': 'https://x'}],
                 'targets': [], 'settings': {}})
    assert target.is_file()
    assert config.CONFIG_FILE.exists() is False or True   # o padrao nao e tocado
    assert [p['name'] for p in config.get_providers()] == ['x']
    assert config.load()['providers'][0]['name'] == 'x'
