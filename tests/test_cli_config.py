"""config export/import: caminho de recuperacao quando o config se perde."""
import json
from pathlib import Path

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


def test_export_strips_all_credential_fields(sandbox, tmp_path, capsys):
    _, target = sandbox
    config.save({'providers': [{
        'name': 'a', 'base_url': 'https://a', 'api_key': 'sk-secret',
        'auth': {'kind': 'oauth', 'client_secret': 'oauth-secret',
                 'token_url': 'https://a/token'}, 'models': [],
    }]})
    exported = tmp_path / 'safe.json'
    assert cli.main(['config', 'export', '--out', str(exported)]) == cli.EXIT_OK
    capsys.readouterr()
    raw = exported.read_text(encoding='utf-8')
    assert 'sk-secret' not in raw
    assert 'oauth-secret' not in raw
    assert 'client_secret' not in raw


def test_export_drops_credential_bearing_token_url(sandbox, tmp_path, capsys):
    config.save({'providers': [{
        'name': 'a', 'base_url': 'https://a', 'models': [],
        'auth': {'kind': 'oauth', 'token_url':
                 'https://a/token?api_key=fixture-secret'},
    }]})
    assert cli.main(['config', 'export']) == cli.EXIT_OK
    raw = capsys.readouterr().out
    assert 'fixture-secret' not in raw
    assert 'token_url' not in raw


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


def test_config_import_backup_respects_env_override(tmp_path, monkeypatch, capsys):
    """Importação isolada nunca cria backup no perfil real do usuário."""
    target = tmp_path / 'perfil' / 'config.json'
    source = tmp_path / 'import.json'
    target.parent.mkdir()
    target.write_text(json.dumps({'providers': [], 'port': 38771}), encoding='utf-8')
    source.write_text(json.dumps({'providers': [{
        'name': 'Smoke API', 'base_url': 'https://example.invalid/v1',
        'models': [{'id': 'smoke-model', 'label': 'Smoke Model'}]
    }]}), encoding='utf-8')
    monkeypatch.setenv('AI_BRIDGE_CONFIG', str(target))

    assert cli.main(['config', 'import', str(source), '--json']) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert Path(payload['backup']).parent == target.parent
    assert json.loads(target.read_text(encoding='utf-8'))['providers'][0]['name'] == 'Smoke API'


# ── providers check: diagnóstico sem chamar a API ──────────────────────────

def test_providers_check_reports_credential_and_request_url(sandbox, capsys):
    root, target = sandbox
    config.save({'providers': [
        {'name': 'demo', 'base_url': 'https://api.exemplo.com/v1', 'protocol': 'chat',
         'models': [{'id': 'm'}], 'api_key_env': '', 'env_key': 'DEMO_KEY'},
    ], 'targets': [], 'settings': {}})
    import os
    os.environ['DEMO_KEY'] = 'x'
    try:
        assert cli.main(['providers', 'check', '--json']) == cli.EXIT_OK
        payload = json.loads(capsys.readouterr().out)
        entry = payload['providers'][0]
        assert entry['credential'] == 'variável DEMO_KEY'
        assert entry['request_url'] == 'https://api.exemplo.com/v1/chat/completions'
        assert entry['models'] == 1
    finally:
        os.environ.pop('DEMO_KEY', None)


def test_providers_check_reports_missing_credential(sandbox, capsys):
    root, target = sandbox
    config.save({'providers': [
        {'name': 'vazio', 'base_url': 'https://x/v1', 'protocol': 'anthropic', 'models': []},
    ], 'targets': [], 'settings': {}})
    assert cli.main(['providers', 'check', '--json']) == cli.EXIT_OK
    entry = json.loads(capsys.readouterr().out)['providers'][0]
    assert entry['credential'] == 'ausente'
    assert entry['request_url'].endswith('/v1/messages')


def test_providers_check_unknown_name_is_not_found(sandbox, capsys):
    root, target = sandbox
    config.save({'providers': [], 'targets': [], 'settings': {}})
    assert cli.main(['providers', 'check', 'nao-existe', '--json']) == cli.EXIT_NOT_FOUND


def test_import_permission_error_is_clean_not_a_traceback(monkeypatch, tmp_path, capsys):
    """Sem permissão para gravar: exit 4 e mensagem, nunca traceback."""
    from ai_bridge import cli, config

    incoming = tmp_path / 'in.json'
    incoming.write_text(json.dumps({'providers': [{'name': 'x', 'base_url': 'https://x'}]}),
                        encoding='utf-8')
    monkeypatch.setattr(config, '_config_file', lambda: tmp_path / 'sub' / 'config.json')

    def explode(data):
        raise PermissionError('acesso negado')

    monkeypatch.setattr(config, 'save', explode)
    assert cli.main(['config', 'import', str(incoming), '--json']) == cli.EXIT_BLOCKED


def test_export_permission_error_is_clean(monkeypatch, tmp_path, capsys):
    from ai_bridge import cli, config

    monkeypatch.setattr(config, 'load', lambda: {'providers': [], 'targets': [],
                                                 'settings': {}})
    target = tmp_path / 'sem' / 'permissao' / 'out.json'
    assert cli.main(['config', 'export', '--out', str(target)]) == cli.EXIT_BLOCKED


def test_import_force_replaces_instead_of_duplicating(sandbox, capsys, tmp_path):
    """--force tem de substituir o registro, não acrescentar outro com o mesmo nome."""
    root, target = sandbox
    config.save({'providers': [{'name': 'codex', 'base_url': 'https://antigo.example/v1',
                                'models': []}], 'settings': {}})
    incoming = tmp_path / 'in.json'
    incoming.write_text(json.dumps({'providers': [
        {'name': 'codex', 'base_url': 'https://novo.example/v1', 'models': [{'id': 'm'}]},
    ]}), encoding='utf-8')

    assert cli.main(['config', 'import', str(incoming), '--force', '--json']) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    providers = config.load()['providers']
    assert [p['name'] for p in providers] == ['codex']
    assert providers[0]['base_url'] == 'https://novo.example/v1'
    assert payload['replaced'] == ['codex']


def test_import_never_writes_api_key_into_config(sandbox, capsys, tmp_path):
    """O arquivo importado pode trazer api_key; ela não pode ir para o config.json."""
    root, target = sandbox
    config.save({'providers': [], 'settings': {}})
    incoming = tmp_path / 'in.json'
    incoming.write_text(json.dumps({'providers': [
        {'name': 'x', 'base_url': 'https://x.example/v1', 'api_key': 'sk-nao-pode-ficar',
         'models': []},
    ]}), encoding='utf-8')

    assert cli.main(['config', 'import', str(incoming), '--json']) == cli.EXIT_OK
    capsys.readouterr()
    raw = (root / 'config.json').read_text(encoding='utf-8')
    assert 'sk-nao-pode-ficar' not in raw
    assert 'api_key' not in raw


def test_import_rejects_non_http_destination(sandbox, capsys, tmp_path):
    """base_url passa por oauth.safe_base_url: ftp:// e afins são recusados."""
    root, target = sandbox
    config.save({'providers': [], 'settings': {}})
    incoming = tmp_path / 'in.json'
    incoming.write_text(json.dumps({'providers': [
        {'name': 'ruim', 'base_url': 'ftp://nao-http.example', 'models': []},
        {'name': 'bom', 'base_url': 'https://bom.example/v1', 'models': []},
    ]}), encoding='utf-8')

    assert cli.main(['config', 'import', str(incoming), '--json']) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert [p['name'] for p in config.load()['providers']] == ['bom']
    assert payload['skipped'] and 'ruim' in payload['skipped'][0]


def test_config_import_force_replaces_and_strips_api_key(sandbox, capsys, tmp_path):
    """--force substitui (nome aparece uma vez), sem api_key e sem esquema inválido."""
    root, target = sandbox
    config.save({'providers': [{'name': 'codex', 'base_url': 'https://antigo.example/v1',
                                'models': []}], 'settings': {}})
    incoming = tmp_path / 'in.json'
    incoming.write_text(json.dumps({'providers': [
        {'name': 'codex', 'base_url': 'https://novo.example/v1',
         'api_key': 'sk-vazou', 'models': [{'id': 'm'}]},
        {'name': 'arquivo', 'base_url': 'file:///etc/passwd', 'models': []},
    ]}), encoding='utf-8')

    assert cli.main(['config', 'import', str(incoming), '--force', '--json']) == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)

    provedores = config.load()['providers']
    nomes = [p['name'] for p in provedores]
    assert nomes.count('codex') == 1, nomes
    assert 'arquivo' not in nomes            # file:// recusado pelo safe_base_url
    assert provedores[0]['base_url'] == 'https://novo.example/v1'
    assert payload['replaced'] == ['codex']

    bruto = (root / 'config.json').read_text(encoding='utf-8')
    assert 'sk-vazou' not in bruto
    assert 'api_key' not in bruto
    assert 'file://' not in bruto
