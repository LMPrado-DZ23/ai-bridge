"""Contrato de streaming: toda resposta SSE termina num sinal terminal.

Vale para as três rotas. Um cliente que recebe stream sem terminal fica pendurado
ou, pior, trata o parcial como final (achados C17, C18, C23).
"""
import json

import httpx
import pytest

from ai_bridge import oauth, proxy


@pytest.fixture
def client(api_token):
    proxy.app.config["TESTING"] = True
    c = proxy.app.test_client()
    # R1: credencial obrigatória no proxy.
    c.environ_base['HTTP_X_BRIDGE_TOKEN'] = api_token
    return c


def _provider(protocol="openai"):
    return {"name": "p", "base_url": "https://x", "protocol": protocol}


def _wire(monkeypatch, *, protocol="openai"):
    provider = _provider(protocol)
    monkeypatch.setattr(proxy, "_select_target", lambda model, wanted: (provider, model))
    monkeypatch.setattr(
        proxy, "_resolve",
        lambda *a, **k: oauth.ResolvedAuth(headers={}, base_url="https://x",
                                           protocol=protocol),
    )
    return provider


class _BrokenStream:
    """Destino que entrega um delta e então cai."""

    status_code = 200

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_lines(self):
        yield 'data: {"choices":[{"delta":{"content":"parcial"}}]}'
        raise httpx.RemoteProtocolError("caiu", request=None)

    def iter_bytes(self):
        yield b'data: {"choices":[{"delta":{"content":"parcial"}}]}\n\n'
        raise httpx.RemoteProtocolError("caiu", request=None)

    def read(self):
        return b""


TERMINAL = ("event: error", "event: message_stop", "data: [DONE]")


@pytest.mark.parametrize("route,payload", [
    ("/v1/messages", {"model": "m", "messages": [], "stream": True}),
    ("/v1/chat/completions", {"model": "m", "messages": [], "stream": True}),
])
def test_broken_upstream_stream_ends_with_a_terminal_signal(client, monkeypatch,
                                                            route, payload):
    _wire(monkeypatch)
    monkeypatch.setattr(proxy.httpx, "stream", lambda *a, **k: _BrokenStream())
    response = client.post(route, data=json.dumps(payload),
                           content_type="application/json")
    body = response.get_data(as_text=True)
    assert any(marker in body for marker in TERMINAL), body[-200:]


def test_streaming_client_receives_sse_even_when_upstream_fails(client, monkeypatch):
    """Quem pediu stream não deve receber JSON de erro cru no lugar do SSE."""
    _wire(monkeypatch)

    def boom(*_a, **_k):
        raise httpx.ConnectError("sem rota")

    monkeypatch.setattr(proxy, "_post_json_resilient", boom)
    response = client.post("/v1/responses",
                           data=json.dumps({"model": "m", "input": "oi",
                                            "stream": True}),
                           content_type="application/json")
    body = response.get_data(as_text=True)
    assert response.headers["Content-Type"].startswith("text/event-stream"), body[:120]
    assert "error" in body


class _TruncatedStream:
    """Destino que entrega deltas e fecha sem finish_reason e sem [DONE]."""

    status_code = 200

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_lines(self):
        yield 'data: {"choices":[{"delta":{"content":"meia"}}]}'

    def iter_bytes(self):
        yield b'data: {"choices":[{"delta":{"content":"meia"}}]}\n\n'

    def read(self):
        return b''


def test_truncated_upstream_is_flagged_on_the_openai_path(client, monkeypatch):
    """Chat Completions: sem finish_reason nem [DONE], o parcial não é sucesso."""
    _wire(monkeypatch)
    monkeypatch.setattr(proxy.httpx, "stream", lambda *a, **k: _TruncatedStream())
    response = client.post('/v1/chat/completions',
                           data=json.dumps({'model': 'm', 'messages': [], 'stream': True}),
                           content_type='application/json')
    body = response.get_data(as_text=True)
    assert '"error"' in body, body[-200:]
    assert body.rstrip().endswith('data: [DONE]')


class _CancelProbe:
    """Registra se o contexto do upstream foi fechado (liberação de recurso)."""

    closed = False

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        type(self).closed = True
        return False

    status_code = 200

    def iter_lines(self):
        for _ in range(50):
            yield 'data: {"choices":[{"delta":{"content":"x"},"finish_reason":null}]}'

    def read(self):
        return b''


def test_client_cancel_closes_the_upstream(monkeypatch):
    """Cliente desconectou: o gerador é fechado e a conexão do destino também."""
    _wire(monkeypatch)
    _CancelProbe.closed = False
    monkeypatch.setattr(proxy.httpx, "stream", lambda *a, **k: _CancelProbe())
    proxy.app.config["TESTING"] = True
    response = proxy.app.test_client().post(
        '/v1/chat/completions',
        data=json.dumps({'model': 'm', 'messages': [], 'stream': True}),
        content_type='application/json', buffered=False)
    iterator = response.response
    next(iterator)                      # consome um evento
    iterator.close()                    # simula desconexão do cliente
    assert _CancelProbe.closed, 'conexão do destino não foi fechada'
