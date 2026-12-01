"""Modo navegador: a UI roda por HTTP local com token, sem pywebview."""
from ai_bridge import browser_mode


class _FakeBridge:
    def state(self):
        return {'ok': True, 'marker': 'real'}

    def echo(self, value):
        return {'ok': True, 'echo': value}

    def _private(self):            # pragma: no cover - não deve ser exposta
        return {'ok': True, 'leak': True}


def _client():
    host = browser_mode.BrowserHost(_FakeBridge())
    host.app.config['TESTING'] = True
    return host, host.app.test_client()


def test_index_requires_the_token():
    host, client = _client()
    assert client.get('/').status_code == 403
    assert client.get('/?t=errado').status_code == 403


def test_index_injects_the_token_and_serves_the_ui():
    host, client = _client()
    response = client.get(f'/?t={host.token}')
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert '__BRIDGE_TOKEN__' in body
    assert 'ab-shell' in body or 'AI Bridge' in body


def test_api_requires_the_header():
    host, client = _client()
    assert client.post('/api/state').status_code == 403
    ok = client.post('/api/state', headers={browser_mode.TOKEN_HEADER: host.token})
    assert ok.status_code == 200 and ok.get_json()['marker'] == 'real'


def test_api_roundtrips_arguments():
    host, client = _client()
    response = client.post('/api/echo', json={'args': ['oi']},
                           headers={browser_mode.TOKEN_HEADER: host.token})
    assert response.get_json()['echo'] == 'oi'


def test_private_methods_are_not_exposed():
    host, client = _client()
    response = client.post('/api/_private', headers={browser_mode.TOKEN_HEADER: host.token})
    assert response.status_code == 404


def test_unknown_method_is_reported():
    host, client = _client()
    response = client.post('/api/nao_existe', headers={browser_mode.TOKEN_HEADER: host.token})
    assert response.status_code == 404
    assert 'indisponível' in response.get_json()['error']


def test_window_controls_are_noops_in_browser_mode():
    host, client = _client()
    response = client.post('/api/minimize', headers={browser_mode.TOKEN_HEADER: host.token})
    assert response.get_json() == {'ok': True, 'noop': True}


def test_traversal_on_static_is_refused():
    host, client = _client()
    assert client.get('/ui/../config.json').status_code in (400, 404)


def test_host_serves_on_loopback_and_stops():
    host = browser_mode.BrowserHost(_FakeBridge())
    url = host.start()
    assert url.startswith('http://127.0.0.1:')
    assert '/?t=' in url
    host.stop()


def test_favicon_is_served_instead_of_404():
    """O único erro de console no modo navegador era o favicon ausente."""
    host, client = _client()
    response = client.get('/assets/icons/ai-bridge.ico')
    assert response.status_code == 200
    assert len(response.data) > 1000


def test_html_declares_the_icon():
    html = (browser_mode.UI_DIR / 'index.html').read_text(encoding='utf-8')
    assert 'rel="icon"' in html
    assert 'assets/icons/ai-bridge.ico' in html


def test_assets_are_not_cached():
    """Cache local servia app.js velho depois de atualizar o aplicativo."""
    host, client = _client()
    response = client.get('/app.js')
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'
