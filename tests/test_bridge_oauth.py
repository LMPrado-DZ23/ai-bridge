"""Bridge/UI-facing OAuth surface: provider CRUD, status and login URL."""
import types
from pathlib import Path

import pytest

from ai_bridge import bridge as bridge_mod
from ai_bridge import config, oauth


OAUTH_PROVIDER = {
    'name': 'Codex',
    'base_url': '',
    'api_key': '',
    'auth': {'kind': 'oauth', 'source': 'codex'},
    'protocol': 'responses',
    'models': [{'id': 'gpt-6-luna', 'label': 'GPT-6 Luna'}],
}


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.setattr(bridge_mod.Bridge, '_sync_connected_targets', lambda self: None)
    monkeypatch.setattr(bridge_mod, 'claude_code', types.SimpleNamespace(is_connected=lambda: False))
    monkeypatch.setattr(bridge_mod, 'claude_desktop', types.SimpleNamespace(is_connected=lambda: False))
    monkeypatch.setattr(bridge_mod, 'codex_mod', types.SimpleNamespace(is_connected=lambda: False))
    return bridge_mod.Bridge()


def test_add_provider_oauth_does_not_require_api_key(bridge, monkeypatch):
    captured = {}
    monkeypatch.setattr(config, 'add_provider',
                        lambda *args, **kwargs: captured.update(args=args, kwargs=kwargs))

    res = bridge.add_provider('Codex', '', '', 'gpt-6-luna|GPT-6 Luna',
                              {'kind': 'oauth', 'source': 'codex'}, 'responses')

    assert res['ok'] is True
    args = captured['args']
    assert args[0] == 'Codex'
    assert args[2] == ''  # sem chave
    assert captured['kwargs']['auth'] == {'kind': 'oauth', 'source': 'codex'}
    assert captured['kwargs']['protocol'] == 'responses'


def test_add_provider_rejects_unknown_oauth_source(bridge):
    res = bridge.add_provider('X', '', '', 'm', {'kind': 'oauth', 'source': 'nope'})
    assert res['ok'] is False
    assert 'desconhecida' in res['error']


def test_add_provider_api_key_still_requires_key(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_providers', lambda: [])
    monkeypatch.setattr(config, 'add_provider',
                        lambda *a, **k: pytest.fail('não deveria salvar sem chave'))
    res = bridge.add_provider('DeepSeek', 'https://api.deepseek.com/v1', '', 'deepseek-chat')
    assert res['ok'] is False
    assert 'Chave de API' in res['error']


def test_get_provider_detail_exposes_auth_without_token(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_providers', lambda: [{**OAUTH_PROVIDER, 'api_key': ''}])
    monkeypatch.setattr(config, 'get_api_key', lambda name: '')
    monkeypatch.setattr(oauth, 'status', lambda provider: {
        'kind': 'oauth', 'source': 'codex', 'connected': True, 'account_id': 'acc',
    })

    detail = bridge.get_provider_detail('Codex')

    assert detail['ok'] is True
    assert detail['auth'] == {'kind': 'oauth', 'source': 'codex'}
    assert detail['protocol'] == 'responses'
    assert detail['auth_status']['connected'] is True
    assert 'access_token' not in str(detail)


def test_test_provider_validates_oauth_session(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_provider', lambda name: OAUTH_PROVIDER)
    monkeypatch.setattr(oauth, 'resolve', lambda provider, force_refresh=False: oauth.ResolvedAuth(
        headers={'Authorization': 'Bearer x'}, base_url='https://chatgpt.com/backend-api/codex',
        protocol='responses', source='codex', account_id='acc-1'))

    res = bridge.test_provider('', '', 'Codex')

    assert res['ok'] is True
    assert res['oauth'] is True
    assert res['verification'] == 'oauth_session'
    assert res['protocol'] == 'responses'
    assert res['account_id'] == 'acc-1'


def test_test_provider_discovers_oauth_models_when_backend_exposes_catalog(bridge, monkeypatch):
    provider = {**OAUTH_PROVIDER, 'name': 'Claude',
                'auth': {'kind': 'oauth', 'source': 'claude'},
                'protocol': 'anthropic'}
    monkeypatch.setattr(config, 'get_provider', lambda name: provider)
    monkeypatch.setattr(oauth, 'resolve', lambda provider, force_refresh=False: oauth.ResolvedAuth(
        headers={'Authorization': 'Bearer x'}, base_url='https://api.anthropic.com/v1',
        protocol='anthropic', source='claude', account_id='acc-1'))
    monkeypatch.setattr(bridge_mod.discovery, 'fetch_models', lambda *args: {
        'ok': True, 'models': [{'id': 'claude-haiku-real'}], 'total': 1,
    })
    saved = {}
    monkeypatch.setattr(config, 'add_provider',
                        lambda *args, **kwargs: saved.update(args=args, kwargs=kwargs))

    res = bridge.test_provider('', '', 'Claude')

    assert res['ok'] is True
    assert res['models'] == ['claude-haiku-real']
    assert res['models_count'] == 1
    assert res['models_saved'] == 1
    assert saved['args'][0] == 'Claude'
    assert saved['args'][3] == [{'id': 'claude-haiku-real'}]
    assert 'modelo(s) descoberto(s)' in res['message']


def test_test_provider_keeps_codex_oauth_without_models_probe(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_provider', lambda name: OAUTH_PROVIDER)
    monkeypatch.setattr(oauth, 'resolve', lambda provider, force_refresh=False: oauth.ResolvedAuth(
        headers={'Authorization': 'Bearer x'}, base_url='https://chatgpt.com/backend-api/codex',
        protocol='responses', source='codex', account_id='acc-1'))
    monkeypatch.setattr(bridge_mod.discovery, 'fetch_models',
                        lambda *args: pytest.fail('Codex não deve sondar /models'))

    res = bridge.test_provider('', '', 'Codex')

    assert res['ok'] is True
    assert res['verification'] == 'oauth_session'
    assert 'models' not in res


def test_test_provider_reports_missing_session(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_provider', lambda name: OAUTH_PROVIDER)

    def boom(provider, force_refresh=False):
        raise oauth.MissingCredentials('Codex', 'codex', 'Rode `codex login`.')

    monkeypatch.setattr(oauth, 'resolve', boom)

    res = bridge.test_provider('', '', 'Codex')

    assert res['ok'] is False
    assert res['auth_required'] is True
    assert 'codex login' in res['error']


def test_get_oauth_login_url_opens_browser(bridge, monkeypatch):
    opened = {}
    monkeypatch.setattr(config, 'get_provider', lambda name: OAUTH_PROVIDER)
    monkeypatch.setattr(bridge_mod.oauth_login, 'begin', lambda provider: {
        'url': 'https://auth.openai.com/oauth/authorize?x=1', 'state': 'st', 'source': 'codex',
        'redirect_uri': 'http://localhost:1455/auth/callback',
    })
    monkeypatch.setattr(bridge_mod.webbrowser, 'open', lambda url: opened.update(url=url))

    res = bridge.get_oauth_login_url('Codex')

    assert res['ok'] is True
    assert res['redirect_uri'] == 'http://localhost:1455/auth/callback'
    assert opened['url'].startswith('https://auth.openai.com/oauth/authorize')


def test_get_oauth_login_url_rejects_api_key_provider(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_provider',
                        lambda name: {'name': 'DeepSeek', 'api_key': 'k', 'models': []})
    res = bridge.get_oauth_login_url('DeepSeek')
    assert res['ok'] is False


def test_presets_include_oauth_sources(bridge):
    presets = bridge.get_presets()['presets']
    oauth_presets = [p for p in presets if (p.get('auth') or {}).get('kind') == 'oauth']
    assert {p['auth']['source'] for p in oauth_presets} >= {'codex', 'claude', 'gemini', 'huggingface'}

def test_reauth_oauth_renews_session(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_provider', lambda name: OAUTH_PROVIDER)
    monkeypatch.setattr(oauth, 'resolve', lambda provider, force_refresh=False: oauth.ResolvedAuth(
        headers={'Authorization': 'Bearer renewed'},
        base_url='https://chatgpt.com/backend-api/codex',
        protocol='responses', source='codex', account_id='acc-1'))

    res = bridge.reauth_oauth('Codex')

    assert res['ok'] is True
    assert res['renewed'] is True
    assert res['source'] == 'codex'
    assert res['account_id'] == 'acc-1'


def test_reauth_falls_back_to_browser_login(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_provider', lambda name: OAUTH_PROVIDER)

    def boom(provider, force_refresh=False):
        raise oauth.MissingCredentials('Codex', 'codex', 'faça login')

    monkeypatch.setattr(oauth, 'resolve', boom)
    monkeypatch.setattr(bridge_mod.proxy, 'get_port', lambda: 38771)
    monkeypatch.setattr(bridge_mod.oauth_login, 'begin', lambda provider: {
        'url': 'https://auth.openai.com/oauth/authorize?x=1', 'state': 's', 'source': 'codex',
    })
    monkeypatch.setattr(bridge_mod.webbrowser, 'open', lambda url: None)

    res = bridge.reauth_oauth('Codex')

    assert res['ok'] is True
    assert res['url'].startswith('https://auth.openai.com/oauth/authorize')
    assert 'login aberto' in res['message'].lower()


def test_reauth_rejects_api_key_provider(bridge, monkeypatch):
    monkeypatch.setattr(config, 'get_provider', lambda name: {
        'name': 'DeepSeek', 'api_key': 'k', 'models': [],
    })
    res = bridge.reauth_oauth('DeepSeek')
    assert res['ok'] is False
    assert 'OAuth' in res['error']

def test_add_provider_oauth_requires_base_url_when_source_has_no_default(bridge):
    res = bridge.add_provider('Cloudflare', '', '', 'm',
                              {'kind': 'oauth', 'source': 'cloudflare'})
    assert res['ok'] is False
    assert 'base_url' in res['error']

def test_catalog_lists_oauth_api_and_custom(bridge):
    catalog = bridge.get_catalog()['catalog']
    by_id = {entry['id']: entry for entry in catalog}
    assert by_id['codex']['kind'] == 'oauth'
    assert by_id['codex']['source'] == 'codex'
    assert by_id['codex']['protocol'] == 'responses'
    assert by_id['claude']['protocol'] == 'anthropic'
    assert by_id['deepseek']['kind'] == 'api_key'
    assert by_id['deepseek']['base_url'].startswith('https://api.deepseek.com')
    assert by_id['anthropic']['protocol'] == 'anthropic'
    assert by_id['custom']['kind'] == 'custom'
    assert all(entry['label'] and entry['description'] for entry in catalog)

def test_add_provider_stores_env_key(bridge, monkeypatch):
    captured = {}
    monkeypatch.setattr(config, 'add_provider',
                        lambda *args, **kwargs: captured.update(args=args, kwargs=kwargs))

    res = bridge.add_provider('Mimo', 'https://x/v1', '', 'm|M',
                              None, 'chat', 'MIMO_API_KEY')

    assert res['ok'] is True
    assert captured['kwargs']['env_key'] == 'MIMO_API_KEY'


def test_catalog_entries_can_carry_env_key(bridge):
    by_id = {entry['id']: entry for entry in bridge.get_catalog()['catalog']}
    assert by_id['mimo']['env_key'] == 'MIMO_API_KEY'
    assert by_id['ollama-cloud']['env_key'] == 'OLLAMA_API_KEY'
    assert by_id['litellm']['env_key'] == 'LITELLM_MASTER_KEY'
    assert by_id['custom']['kind'] == 'custom'


def test_codex_source_uses_registered_callback():
    assert oauth.SOURCES['codex'].callback_url == 'http://localhost:1455/auth/callback'
    assert oauth.SOURCES['claude'].callback_url.startswith('http://localhost:')


def test_open_external_allows_cookie_editor(monkeypatch):
    import webbrowser
    opened = []
    monkeypatch.setattr(webbrowser, 'open', lambda url: opened.append(url))
    res = bridge_mod.Bridge().open_external(
        'https://chromewebstore.google.com/detail/cookie-editor/ookdjilphngeeeghgngjabigmpepanpl')
    assert res['ok'] is True
    assert opened and opened[0].startswith('https://chromewebstore.google.com/')


def test_open_external_rejects_other_hosts():
    res = bridge_mod.Bridge().open_external('https://evil.example/phish')
    assert res['ok'] is False


def test_cookie_editor_shortcut_in_ui():
    root = Path(__file__).resolve().parents[1]
    js = (root / "ai_bridge" / "ui" / "app.js").read_text(encoding="utf-8")
    html = (root / "ai_bridge" / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-cookie-editor"' in html
    assert "ookdjilphngeeeghgngjabigmpepanpl" in js
    assert "open_external" in js


def test_maximize_window_toggles_state():
    class FakeWindow:
        def __init__(self):
            self.calls = []
        def maximize(self):
            self.calls.append('maximize')
        def restore(self):
            self.calls.append('restore')

    b = bridge_mod.Bridge()
    fake = FakeWindow()
    b.set_window(fake)
    first = b.maximize_window()
    second = b.maximize_window()
    assert first == {'ok': True, 'state': 'maximized'}
    assert second == {'ok': True, 'state': 'normal'}
    assert fake.calls == ['maximize', 'restore']


def test_set_window_geometry_clamps_and_moves():
    class FakeWindow:
        def __init__(self):
            self.ops = []
        def move(self, x, y):
            self.ops.append(('move', x, y))
        def resize(self, w, h):
            self.ops.append(('resize', w, h))

    b = bridge_mod.Bridge()
    fake = FakeWindow()
    b.set_window(fake)
    res = b.set_window_geometry(10, 20, 100, 100)
    assert res['ok'] is True
    assert fake.ops == [('move', 10, 20), ('resize', 560, 480)]


def test_edge_resize_zones_in_ui():
    root = Path(__file__).resolve().parents[1]
    html = (root / "ai_bridge" / "ui" / "index.html").read_text(encoding="utf-8")
    js = (root / "ai_bridge" / "ui" / "app.js").read_text(encoding="utf-8")
    for direction in ("n", "s", "e", "w", "ne", "nw", "se", "sw"):
        assert f'data-resize="{direction}"' in html
    assert "set_window_geometry" in js and "get_window_geometry" in js


def test_chatgpt_web_preset_exists():
    from ai_bridge.bridge import Bridge
    catalog = Bridge().get_catalog()['catalog']
    entry = next((c for c in catalog if c['id'] == 'chatgpt-web'), None)
    assert entry is not None
    assert entry['base_url'] == 'http://127.0.0.1:17841/v1'
    assert entry['protocol'] == 'responses'
