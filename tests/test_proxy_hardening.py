"""Endurecimento do proxy (revisão adversarial): CSRF, tamanho e upstream inválido."""
import json

import pytest

from ai_bridge import proxy


@pytest.fixture
def client(api_token):
    proxy.app.config['TESTING'] = True
    with proxy.app.test_client() as test_client:
        # R1: credencial obrigatória no proxy.
        test_client.environ_base['HTTP_X_BRIDGE_TOKEN'] = api_token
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


# ─── destino e teto de stream (round 12) ─────────────────────────────────

@pytest.mark.parametrize('bad', ['file:///etc/passwd', 'ftp://x/y', 'javascript:1',
                                 'https://user:pass@x/y', 'https://', ''])
def test_invalid_destination_is_refused(bad):
    from ai_bridge import oauth

    with pytest.raises(oauth.DestinationError):
        oauth.safe_base_url(bad)


@pytest.mark.parametrize('good', ['https://api.anthropic.com', 'http://127.0.0.1:1234/v1',
                                  'https://x/y/'])
def test_valid_destination_is_normalized(good):
    from ai_bridge import oauth

    assert not oauth.safe_base_url(good).endswith('/')


def test_resolve_refuses_a_non_http_destination():
    from ai_bridge import oauth

    with pytest.raises(oauth.DestinationError):
        oauth.resolve({'base_url': 'file:///etc/passwd', 'api_key': 'k',
                       'protocol': 'anthropic'})


def test_proxy_answers_400_instead_of_500_for_a_bad_destination(monkeypatch):
    """Destino inválido é erro de configuração: JSON 400, não 500 do Flask."""
    from ai_bridge import oauth, proxy

    def boom(*_args, **_kwargs):
        raise oauth.DestinationError('destino precisa começar com http://')

    provider = {'name': 'x', 'base_url': 'file:///etc/passwd', 'protocol': 'anthropic'}
    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', boom)
    proxy.app.config['TESTING'] = True
    response = proxy.app.test_client().post(
        '/v1/messages', data=json.dumps({'model': 'm', 'messages': []}),
        content_type='application/json')
    assert response.status_code == 400
    payload = response.get_json()
    assert payload['error']['type'] == 'invalid_request_error'


def test_stream_stops_above_the_byte_cap():
    from ai_bridge import oauth, proxy

    class FakeResponse:
        status_code = 200

        def iter_bytes(self):
            for _ in range(4):
                yield b'x' * (proxy.MAX_STREAM_BYTES // 2)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b''

    class FakeStream:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return FakeResponse()

        def __exit__(self, *exc):
            return False

    original = proxy.httpx.stream
    proxy.httpx.stream = lambda *a, **k: FakeStream()
    try:
        auth = oauth.ResolvedAuth(headers={}, base_url='https://x', protocol='anthropic')
        response = proxy._upstream_stream('https://x/messages', {}, auth, 'error')
        parts = [part if isinstance(part, bytes) else part.encode('utf-8')
                 for part in response.response]
        body = b''.join(parts).decode('utf-8', 'replace')
    finally:
        proxy.httpx.stream = original
    assert 'event: error' in body
    assert 'limite de 64 MiB' in body
    assert len(body) < proxy.MAX_STREAM_BYTES * 2


def test_upstream_stream_sanitizes_exception_text(monkeypatch):
    """Exceções do destino não podem virar dados SSE sem redação."""
    from ai_bridge import oauth, proxy

    def explode(*args, **kwargs):
        raise RuntimeError('upstream leaked sk-ant-FAKESECRET1234567890')

    monkeypatch.setattr(proxy, '_http_stream', explode)
    auth = oauth.ResolvedAuth(headers={}, base_url='https://x', protocol='anthropic')
    response = proxy._upstream_stream('https://x/messages', {}, auth, 'error')
    body = b''.join(
        part if isinstance(part, bytes) else part.encode('utf-8')
        for part in response.response
    ).decode('utf-8', 'replace')

    assert 'event: error' in body
    assert 'FAKESECRET' not in body
    assert 'falha ao ler o stream do destino' in body


def test_messages_stream_sanitizes_translation_exception(monkeypatch):
    """Falha de tradução no stream informa erro estável, sem texto da exceção."""
    from ai_bridge import oauth, proxy

    provider = {'name': 'p', 'base_url': 'https://x', 'protocol': 'openai'}
    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
        headers={}, base_url='https://x', protocol='openai'))

    class FakeStream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def iter_lines(self):
            raise RuntimeError('translation leaked sk-probe-FAKESECRET123456')

        def read(self):
            return b''

    monkeypatch.setattr(proxy.httpx, 'stream', lambda *a, **k: FakeStream())
    response = proxy.app.test_client().post(
        '/v1/messages',
        data=json.dumps({'model': 'm', 'stream': True,
                         'messages': [{'role': 'user', 'content': 'oi'}]}),
        content_type='application/json')
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'event: error' in body
    assert 'FAKESECRET' not in body
    assert 'falha ao processar o stream do destino' in body


def test_sse_status_errors_do_not_forward_upstream_body(monkeypatch):
    """Corpos HTTP de erro do provedor ficam no log redigido, nunca no SSE."""
    from ai_bridge import oauth, proxy

    class ErrorStream:
        status_code = 502

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'provider leaked sk-ant-FAKESECRET1234567890'

        def iter_lines(self):
            return iter(())

        def iter_bytes(self):
            return iter(())

    provider = {'name': 'p', 'base_url': 'https://x', 'protocol': 'openai'}
    auth = oauth.ResolvedAuth(headers={}, base_url='https://x', protocol='anthropic')
    monkeypatch.setattr(proxy, '_http_stream', lambda *a, **k: ErrorStream())
    passthrough = proxy._upstream_stream('https://x/messages', {}, auth, 'error')
    passthrough_body = passthrough.get_data(as_text=True)
    assert 'HTTP 502' in passthrough_body
    assert 'FAKESECRET' not in passthrough_body

    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
        headers={}, base_url='https://x', protocol='openai'))
    messages = proxy.app.test_client().post(
        '/v1/messages',
        data=json.dumps({'model': 'm', 'stream': True,
                         'messages': [{'role': 'user', 'content': 'oi'}]}),
        content_type='application/json')
    chat = proxy.app.test_client().post(
        '/v1/chat/completions',
        data=json.dumps({'model': 'm', 'stream': True,
                         'messages': [{'role': 'user', 'content': 'oi'}]}),
        content_type='application/json')
    for response in (messages, chat):
        body = response.get_data(as_text=True)
        assert response.status_code == 200
        assert 'HTTP 502' in body
        assert 'FAKESECRET' not in body


def test_malformed_message_returns_400_not_500(monkeypatch):
    """Cliente mandou `messages: [{}]`: erro do pedido, não do servidor."""
    from ai_bridge import oauth, proxy

    provider = {'name': 'p', 'base_url': 'https://x', 'protocol': 'openai'}
    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
        headers={}, base_url='https://x', protocol='openai'))
    proxy.app.config['TESTING'] = True
    response = proxy.app.test_client().post(
        '/v1/messages', data=json.dumps({'model': 'm', 'messages': [{}]}),
        content_type='application/json')
    assert response.status_code == 400
    assert response.get_json()['error']['type'] == 'invalid_request_error'


def test_upstream_200_without_json_returns_502(monkeypatch):
    """Portal de captura/proxy corporativo responde 200 com HTML."""
    from ai_bridge import oauth, proxy

    provider = {'name': 'p', 'base_url': 'https://x', 'protocol': 'openai'}
    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
        headers={}, base_url='https://x', protocol='openai'))

    class FakeResponse:
        status_code = 200
        text = '<html>login</html>'

        def json(self):
            raise ValueError('Expecting value')

    monkeypatch.setattr(proxy, '_post_json_resilient', lambda *a, **k: FakeResponse())
    proxy.app.config['TESTING'] = True
    response = proxy.app.test_client().post(
        '/v1/responses', data=json.dumps({'model': 'm', 'input': 'oi'}),
        content_type='application/json')
    assert response.status_code == 502
    assert 'sem JSON' in response.get_json()['error']['message']


# ─── invariantes de /v1/chat/completions (round 22) ──────────────────────

def _client():
    proxy.app.config['TESTING'] = True
    return proxy.app.test_client()


def test_openai_client_against_an_anthropic_provider_gets_a_clear_refusal(monkeypatch):
    """Anthropic não tem /chat/completions: 501 claro, não 404 confuso do destino."""
    from ai_bridge import oauth, proxy

    provider = {'name': 'claude', 'base_url': 'https://api.anthropic.com',
                'protocol': 'anthropic'}
    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
        headers={}, base_url='https://api.anthropic.com', protocol='anthropic'))
    response = _client().post('/v1/chat/completions',
                              data=json.dumps({'model': 'm',
                                               'messages': [{'role': 'user', 'content': 'oi'}]}),
                              content_type='application/json')
    assert response.status_code == 501
    assert '/messages' in response.get_json()['error']['message']


def test_stream_always_ends_with_done(monkeypatch):
    """Cliente OpenAI trava se o destino não mandar [DONE]: garantimos o fim."""
    from ai_bridge import oauth, proxy

    provider = {'name': 'p', 'base_url': 'https://x', 'protocol': 'openai'}
    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
        headers={}, base_url='https://x', protocol='openai'))

    class FakeStream:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        status_code = 200

        def iter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"oi"}}]}'   # sem [DONE]

        def read(self):
            return b''

    monkeypatch.setattr(proxy.httpx, 'stream', lambda *a, **k: FakeStream())
    response = _client().post('/v1/chat/completions',
                              data=json.dumps({'model': 'm', 'stream': True,
                                               'messages': [{'role': 'user', 'content': 'oi'}]}),
                              content_type='application/json')
    body = response.get_data(as_text=True)
    assert body.rstrip().endswith('data: [DONE]'), body[-120:]


def test_midstream_protocol_error_still_signals_the_client(monkeypatch):
    """Erro de protocolo no meio do stream não pode cortar sem evento terminal."""
    import httpx

    from ai_bridge import oauth, proxy

    provider = {'name': 'p', 'base_url': 'https://x', 'protocol': 'openai'}
    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
        headers={}, base_url='https://x', protocol='openai'))

    class FakeStream:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        status_code = 200

        def iter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"parcial"}}]}'
            raise httpx.RemoteProtocolError('conexão caiu', request=None)

        def read(self):
            return b''

    monkeypatch.setattr(proxy.httpx, 'stream', lambda *a, **k: FakeStream())
    response = _client().post('/v1/messages',
                              data=json.dumps({'model': 'm', 'stream': True,
                                               'messages': [{'role': 'user', 'content': 'oi'}]}),
                              content_type='application/json')
    body = response.get_data(as_text=True)
    assert 'event: message_start' in body
    assert 'event: error' in body, body[-200:]


def test_logs_do_not_carry_credentials(monkeypatch, caplog):
    """Redação nos logs: mensagem de destino pode trazer segredo colado."""
    import logging

    from ai_bridge import proxy

    assert 'sk-ant-SEGREDO1234567890ABCDEF' not in proxy._redact_log('falhou: sk-ant-SEGREDO1234567890ABCDEF')
    assert 'REDACTED' in proxy._redact_log('falhou: sk-ant-SEGREDO1234567890ABCDEF')

    with caplog.at_level(logging.WARNING, logger='ai_bridge.proxy'):
        from ai_bridge import oauth, proxy as proxy_mod

        provider = {'name': 'p', 'base_url': 'https://x', 'protocol': 'openai'}
        monkeypatch.setattr(proxy_mod, '_select_target', lambda model, wanted: (provider, model))
        monkeypatch.setattr(proxy_mod, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
            headers={}, base_url='https://x', protocol='openai'))

        class Boom:
            status_code = 200

            def __init__(self, *a, **k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def iter_lines(self):
                yield 'data: {}'
                raise RuntimeError('token sk-ant-SEGREDO1234567890ABCDEF no corpo')

            def read(self):
                return b''

        monkeypatch.setattr(proxy_mod.httpx, 'stream', lambda *a, **k: Boom())
        proxy_mod.app.config['TESTING'] = True
        proxy_mod.app.test_client().post(
            '/v1/messages', data=json.dumps({'model': 'm', 'messages': [], 'stream': True}),
            content_type='application/json').get_data()

    assert 'sk-ant-SEGREDO1234567890ABCDEF' not in caplog.text


# ── Validação de entrada: erro do cliente não pode virar "Model not found" ──

def _post_json(client, path, payload):
    return client.post(path, data=payload, headers={'Content-Type': 'application/json'})


def test_malformed_json_is_400_not_model_not_found(client):
    response = _post_json(client, '/v1/messages', '{isso nao e json')
    assert response.status_code == 400
    body = response.get_json()
    assert body['error']['type'] == 'invalid_request_error'
    assert 'JSON' in body['error']['message']


def test_empty_body_is_400(client):
    assert _post_json(client, '/v1/messages', '').status_code == 400
    assert _post_json(client, '/v1/chat/completions', '').status_code == 400


def test_missing_messages_field_is_400_on_both_client_protocols(client):
    """Campo ausente virava 200 e era repassado ao provedor. Lista vazia passa:
    quem decide é a API do destino (que responde 400)."""
    anthropic = client.post('/v1/messages', json={'model': 'x', 'max_tokens': 8})
    openai = client.post('/v1/chat/completions', json={'model': 'x'})
    assert anthropic.status_code == 400 and openai.status_code == 400
    assert 'messages' in anthropic.get_json()['error']['message']
    assert openai.get_json()['error']['code'] == 'invalid_request'
    # Lista vazia é aceita na borda (não é 400 de validação nossa).
    assert client.post('/v1/messages', json={'model': 'x', 'messages': []}).status_code != 400


def test_responses_requires_input(client):
    response = client.post('/v1/responses', json={'model': 'x'})
    assert response.status_code == 400
    assert 'input' in response.get_json()['error']['message']


def test_upstream_error_body_is_not_double_encoded(client, monkeypatch):
    """Erro do destino vinha como string dentro de error.message (duplo encode)."""
    from ai_bridge import oauth, proxy

    provider = {'name': 'p', 'base_url': 'https://x', 'protocol': 'openai'}
    monkeypatch.setattr(proxy, '_select_target', lambda model, wanted: (provider, model))
    monkeypatch.setattr(proxy, '_resolve', lambda *a, **k: oauth.ResolvedAuth(
        headers={}, base_url='https://x', protocol='openai'))

    class Resp:
        status_code = 401
        text = '{"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}'

        def json(self):
            import json as _json
            return _json.loads(self.text)

    monkeypatch.setattr(proxy, '_post_json_resilient', lambda *a, **k: Resp())
    response = client.post('/v1/messages', json={
        'model': 'm', 'max_tokens': 8, 'messages': [{'role': 'user', 'content': 'oi'}]})
    assert response.status_code == 401
    body = response.get_json()
    assert body['error']['type'] == 'authentication_error'
    assert body['error']['message'] == 'invalid x-api-key'
    assert '{' not in body['error']['message']
