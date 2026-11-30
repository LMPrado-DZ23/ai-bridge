"""Endurecimento do proxy (revisão adversarial): CSRF, tamanho e upstream inválido."""
import json

import pytest

from ai_bridge import proxy


@pytest.fixture
def client():
    proxy.app.config['TESTING'] = True
    with proxy.app.test_client() as test_client:
        yield test_client


def _post(client, *, origin=None, body=None):
    headers = {'Content-Type': 'text/plain'}   # sem preflight no navegador
    if origin:
        headers['Origin'] = origin
    return client.post('/v1/messages', data=json.dumps(body or {'model': 'x'}),
                       headers=headers)


# ─── CSRF: navegador não pode usar a sessão do usuário ─────────────────────

def test_browser_origin_is_refused(monkeypatch):
    monkeypatch.delenv(proxy.ALLOWED_ORIGINS_ENV, raising=False)
    with proxy.app.test_client() as client:
        response = _post(client, origin='http://evil.example')
    assert response.status_code == 403
    payload = response.get_json()
    assert 'origem' in payload['error']['message']


def test_request_without_origin_is_not_refused_by_the_guard():
    with proxy.app.test_client() as client:
        response = _post(client)          # SDK/CLI não manda Origin
    assert response.status_code != 403


def test_origin_allowlist_can_be_configured(monkeypatch):
    monkeypatch.setenv(proxy.ALLOWED_ORIGINS_ENV, 'http://localhost:3000, http://127.0.0.1:5173')
    with proxy.app.test_client() as client:
        allowed = _post(client, origin='http://localhost:3000')
        trailing = _post(client, origin='http://127.0.0.1:5173/')
        blocked = _post(client, origin='http://evil.example')
    assert allowed.status_code != 403
    assert trailing.status_code != 403
    assert blocked.status_code == 403


def test_get_requests_are_not_affected_by_the_origin_guard():
    with proxy.app.test_client() as client:
        response = client.get('/health', headers={'Origin': 'http://evil.example'})
    assert response.status_code == 200


# ─── limite de corpo ───────────────────────────────────────────────────────

def test_oversized_body_is_rejected_with_413(monkeypatch):
    monkeypatch.setattr(proxy.app, 'config', {**proxy.app.config, 'MAX_CONTENT_LENGTH': 128})
    with proxy.app.test_client() as client:
        response = client.post('/v1/messages', data='x' * 1024,
                               headers={'Content-Type': 'application/json'})
    assert response.status_code == 413
    assert response.get_json()['error']['type'] == 'invalid_request_error'


def test_default_body_limit_is_bounded():
    assert proxy.MAX_CONTENT_LENGTH == 32 * 1024 * 1024


# ─── upstream que responde 200 sem JSON ────────────────────────────────────

class _FakeResponse:
    def __init__(self, status_code=200, text='<html>erro</html>'):
        self.status_code = status_code
        self.text = text

    def json(self):
        raise ValueError('não é json')


def _auth():
    from ai_bridge import oauth

    return oauth.ResolvedAuth(headers={}, base_url='https://exemplo', protocol='openai')


def test_non_json_upstream_answer_becomes_502(monkeypatch):
    monkeypatch.setattr(proxy.httpx, 'post', lambda *a, **k: _FakeResponse())
    with proxy.app.test_request_context('/'):
        response = proxy._passthrough(_auth(), 'https://exemplo/v1', {'a': 1}, stream=False)
    assert response[1] == 502
    assert 'não era JSON' in response[0].get_json()['error']['message']


def test_upstream_error_status_is_forwarded(monkeypatch):
    monkeypatch.setattr(proxy.httpx, 'post',
                        lambda *a, **k: _FakeResponse(status_code=429, text='rate limited'))
    with proxy.app.test_request_context('/'):
        response = proxy._passthrough(_auth(), 'https://exemplo/v1', {}, stream=False)
    assert response[1] == 429
