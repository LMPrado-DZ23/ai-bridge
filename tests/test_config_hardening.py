"""Configuração (revisão adversarial): permissão, atomicidade e migração de chaves."""
import json
import stat
import sys

import pytest

from ai_bridge import config


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    cfg_file = tmp_path / 'config.json'
    cfg_dir = tmp_path
    monkeypatch.setattr(config, 'CONFIG_FILE', cfg_file)
    monkeypatch.setattr(config, 'CONFIG_DIR', cfg_dir)
    return tmp_path


def test_saved_config_is_not_world_readable(isolated):
    config.save({'providers': [], 'settings': {}})
    target = isolated / 'config.json'
    assert target.is_file()
    if sys.platform != 'win32':
        assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_save_roundtrips_and_leaves_no_temp_files(isolated):
    payload = {'providers': [{'name': 'X', 'models': []}], 'settings': {'a': True}}
    config.save(payload)
    assert json.loads((isolated / 'config.json').read_text(encoding='utf-8')) == payload
    leftovers = [item.name for item in isolated.iterdir() if item.name.startswith('.tmp-')]
    assert leftovers == []


def test_add_provider_deduplicates_imported_models(isolated, monkeypatch):
    monkeypatch.setattr(config, '_KEYRING_AVAILABLE', False)
    config.add_provider('API', 'https://example.test/v1', '', [
        {'id': 'model-a', 'label': 'Model A'},
        {'id': 'model-a', 'label': 'Model A (duplicado)'},
        {'id': 'model-b', 'label': 'Model B'},
    ])

    provider = config.get_providers()[0]
    assert [model['id'] for model in provider['models']] == ['model-a', 'model-b']
    assert [model['value'] for model in config.all_picker_models()] == [
        'API/model-a', 'API/model-b'
    ]


def test_get_providers_normalizes_legacy_duplicate_models(isolated, monkeypatch):
    monkeypatch.setattr(config, '_KEYRING_AVAILABLE', False)
    config.save({'providers': [{
        'name': 'API',
        'base_url': 'https://example.test/v1',
        'models': [
            {'id': 'model-a', 'label': 'Model A'},
            {'id': 'model-a', 'label': 'Model A (antigo)'},
            {'id': 'model-b', 'label': 'Model B'},
        ],
    }]})

    provider = config.get_providers()[0]

    assert provider['models'] == [
        {'id': 'model-a', 'label': 'Model A'},
        {'id': 'model-b', 'label': 'Model B'},
    ]
    # Read normalization is intentionally non-destructive until a later save.
    assert len(config.load()['providers'][0]['models']) == 3


def test_provider_test_record_is_redacted_and_bounded(isolated, monkeypatch):
    monkeypatch.setattr(config, '_KEYRING_AVAILABLE', False)
    config.save({'providers': [{'name': 'API', 'models': []}]})

    assert config.set_provider_test('API', {
        'ok': True,
        'verification': 'oauth_session',
        'models_count': 3,
        'message': 'ok',
        'api_key': 'não deve ser salvo',
    }) is True

    record = config.load()['providers'][0]['last_test']
    assert record['ok'] is True
    assert record['models_count'] == 3
    assert 'api_key' not in record
    assert 'não deve ser salvo' not in json.dumps(record, ensure_ascii=False)


def test_get_providers_rejects_malformed_persisted_test_status(isolated, monkeypatch):
    monkeypatch.setattr(config, '_KEYRING_AVAILABLE', False)
    config.save({'providers': [{'name': 'API', 'models': [], 'last_test': 'não é um objeto'}]})

    assert config.get_providers()[0]['last_test'] is None


def test_escaped_model_migration_repairs_ids_and_active_model(isolated, monkeypatch):
    monkeypatch.setattr(config, '_KEYRING_AVAILABLE', False)
    config.save({'providers': [{
        'name': 'API', 'models': [{'id': r'model-a\nmodel-b', 'label': r'model-a\nmodel-b'}],
    }], 'active_model': r'API/model-a\nmodel-b'})

    provider = config.get_providers()[0]

    assert [model['id'] for model in provider['models']] == ['model-a', 'model-b']
    assert config.load()['active_model'] == 'API/model-a'
    assert any(item.name.startswith('config.json.ai-bridge-models-backup')
               for item in isolated.iterdir())


def test_two_saves_do_not_collide(isolated):
    config.save({'n': 1})
    config.save({'n': 2})
    assert json.loads((isolated / 'config.json').read_text(encoding='utf-8')) == {'n': 2}


def test_save_does_not_follow_a_pre_created_temp_symlink(isolated):
    """Nome previsível permitiria a um atacante local desviar a escrita."""
    target = isolated / 'config.json'
    config.save({'ok': True})
    # um `.tmp-<pid>` preparado por outro processo não deve ser usado
    planted = isolated / f'.tmp-{__import__("os").getpid()}'
    planted.write_text('armadilha', encoding='utf-8')
    config.save({'ok': 'depois'})
    assert json.loads(target.read_text(encoding='utf-8')) == {'ok': 'depois'}
    assert planted.read_text(encoding='utf-8') == 'armadilha'


# ─── migração de chave em texto puro para o keyring ────────────────────────

def test_legacy_plaintext_key_moves_to_keyring_and_leaves_the_file(isolated, monkeypatch):
    stored = {}

    monkeypatch.setattr(config, '_KEYRING_AVAILABLE', True)
    monkeypatch.setattr(config, '_set_key', lambda name, key: stored.__setitem__(name, key))
    config.save({'providers': [
        {'name': 'OpenAI', 'api_key': 'sk-segredo', 'models': []},
        {'name': 'Claude', 'models': []},
    ]})

    providers = config.get_providers()

    # a chave sai do arquivo; a UI recebe o campo vazio como placeholder
    assert providers[0]['api_key'] == ''
    assert stored == {'OpenAI': 'sk-segredo'}
    raw = json.loads((isolated / 'config.json').read_text(encoding='utf-8'))
    assert 'sk-segredo' not in json.dumps(raw)


def test_config_without_keys_is_untouched(isolated, monkeypatch):
    calls = []
    monkeypatch.setattr(config, '_set_key', lambda *a: calls.append(a))
    config.save({'providers': [{'name': 'Claude', 'models': []}]})
    before = (isolated / 'config.json').read_text(encoding='utf-8')
    config.get_providers()
    after = (isolated / 'config.json').read_text(encoding='utf-8')
    assert before == after
    assert calls == []


# ─── resiliência a arquivo corrompido ──────────────────────────────────────

def test_corrupt_config_is_preserved_not_deleted(isolated):
    target = isolated / 'config.json'
    target.write_text('{nao é json', encoding='utf-8')
    data = config.load()
    assert isinstance(data, dict)
    assert target.exists() is False                      # renomeado, não apagado
    backups = [item.name for item in isolated.iterdir() if item.name.startswith('config.corrupt-')]
    assert len(backups) == 1
    assert (isolated / backups[0]).read_text(encoding='utf-8') == '{nao é json'


def test_non_dict_config_falls_back_to_defaults(isolated):
    (isolated / 'config.json').write_text('[1, 2]', encoding='utf-8')
    assert isinstance(config.load(), dict)


def test_settings_merge_ignores_unknown_keys(isolated):
    config.save({'settings': {'unknown': 'x', 'start_with_windows': True}})
    settings = config.get_settings()
    assert 'unknown' not in settings
    assert settings['start_with_windows'] is True


def test_remove_provider_deletes_both_api_key_and_cookie(isolated, monkeypatch):
    """Apagar o provedor tem de apagar a chave E o cookie do keyring.

    Antes só `_delete_key(name)` era chamado: o cookie em `cookie::<nome>`
    continuava guardado depois que o provedor sumia da tela.
    """
    deleted = []
    monkeypatch.setattr(config, '_delete_key', lambda key: deleted.append(key))
    config.save({'providers': [{'name': 'meu', 'models': []}], 'settings': {}})

    config.remove_provider('meu')

    assert 'meu' in deleted
    assert config._cookie_key('meu') in deleted
    assert config.load()['providers'] == []


def test_remove_provider_only_touches_the_named_provider(isolated, monkeypatch):
    deleted = []
    monkeypatch.setattr(config, '_delete_key', lambda key: deleted.append(key))
    config.save({'providers': [{'name': 'a', 'models': []},
                               {'name': 'b', 'models': []}], 'settings': {}})

    config.remove_provider('a')

    assert deleted == ['a', 'cookie::a']
    assert [p['name'] for p in config.load()['providers']] == ['b']


def test_remove_provider_deletes_cookie_from_keyring(isolated, monkeypatch):
    """Depois de remove_provider, get_cookie(nome) tem de vir vazio."""
    guardado = {}
    monkeypatch.setattr(config, '_set_key', lambda key, value: guardado.__setitem__(key, value))
    monkeypatch.setattr(config, '_get_key', lambda key: guardado.get(key, ''))
    monkeypatch.setattr(config, '_delete_key', lambda key: guardado.pop(key, None))
    config.save({'providers': [{'name': 'com-cookie', 'models': []}], 'settings': {}})

    config.add_provider(name='com-cookie', base_url='https://x.example/v1', api_key='',
                        models=[], auth={'kind': 'cookie'}, cookie='session=abc')
    assert config.get_cookie('com-cookie') == 'session=abc'

    config.remove_provider('com-cookie')

    assert config.get_cookie('com-cookie') == ''
    assert config._cookie_key('com-cookie') not in guardado
    assert all(p['name'] != 'com-cookie' for p in config.load()['providers'])
