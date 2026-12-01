"""Fallback opt-in do roteador ligado ao proxy.

Padrão: uma única tentativa (comportamento anterior). Com `routing.allow_fallback`
na configuração, falha **transitória** tenta o próximo provedor; erro de
autenticação/pedido (4xx) **nunca** troca de destino.
"""
import pytest

from ai_bridge import config, oauth, proxy


def _auth(provider):
    return oauth.ResolvedAuth(headers={'x': provider['name']},
                              base_url=provider['base_url'], protocol='chat',
                              source='api_key')


PROVIDERS = [
    {'name': 'A', 'base_url': 'https://a.example/v1', 'priority': 1},
    {'name': 'B', 'base_url': 'https://b.example/v1', 'priority': 2},
    {'name': 'C', 'base_url': 'https://c.example/v1', 'priority': 3},
]


class Resp:
    def __init__(self, status_code, text='corpo'):
        self.status_code = status_code
        self.text = text

    def json(self):
        return {'ok': True}


@pytest.fixture
def upstream(monkeypatch):
    """Fake httpx.post que registra (url, provider) e devolve a fila dada."""
    calls = []
    queue = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append({'url': url, 'headers': headers})
        return queue.pop(0) if queue else Resp(200)

    monkeypatch.setattr(proxy.httpx, 'post', fake_post)
    monkeypatch.setattr(proxy.cfg, 'get_providers', lambda: [dict(p) for p in PROVIDERS])
    monkeypatch.setattr(proxy, '_resolve', _auth)
    return calls, queue


def _set_policy(monkeypatch, allow, attempts=3):
    monkeypatch.setattr(proxy.cfg, 'get_routing_policy',
                        lambda: {'allow_fallback': allow, 'max_attempts': attempts})


# ─── padrão: uma tentativa só ──────────────────────────────────────────────

def test_default_policy_makes_a_single_attempt(upstream, monkeypatch):
    calls, queue = upstream
    _set_policy(monkeypatch, allow=False)
    queue.append(Resp(503))

    result = proxy._post_json_resilient(PROVIDERS[0], _auth(PROVIDERS[0]),
                                        '/chat/completions', {})

    assert result.status_code == 503          # devolve o erro, não engole
    assert len(calls) == 1
    assert calls[0]['url'] == 'https://a.example/v1/chat/completions'


def test_config_default_policy_is_single_attempt(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'CONFIG_FILE', tmp_path / 'config.json')
    policy = config.get_routing_policy()
    assert policy == {'allow_fallback': False, 'max_attempts': 1}


# ─── opt-in: fallback só em falha transitória ──────────────────────────────

def test_transient_failure_falls_back_to_the_next_provider(upstream, monkeypatch):
    calls, queue = upstream
    _set_policy(monkeypatch, allow=True)
    queue.extend([Resp(503), Resp(200)])

    result = proxy._post_json_resilient(PROVIDERS[0], _auth(PROVIDERS[0]),
                                        '/chat/completions', {'m': 1})

    assert result.status_code == 200
    assert [call['url'] for call in calls] == [
        'https://a.example/v1/chat/completions',
        'https://b.example/v1/chat/completions',
    ]


def test_authentication_error_never_switches_destination(upstream, monkeypatch):
    """401 não é falha do destino: repetir mandaria o contexto a outro provedor."""
    calls, queue = upstream
    _set_policy(monkeypatch, allow=True)
    queue.append(Resp(401))

    result = proxy._post_json_resilient(PROVIDERS[0], _auth(PROVIDERS[0]),
                                        '/chat/completions', {})

    assert result.status_code == 401
    assert len(calls) == 1


@pytest.mark.parametrize('status', [400, 403, 404, 422])
def test_client_errors_do_not_fall_back(upstream, monkeypatch, status):
    calls, queue = upstream
    _set_policy(monkeypatch, allow=True)
    queue.append(Resp(status))
    proxy._post_json_resilient(PROVIDERS[0], _auth(PROVIDERS[0]), '/chat/completions', {})
    assert len(calls) == 1


def test_transport_error_falls_back(upstream, monkeypatch):
    calls, queue = upstream
    _set_policy(monkeypatch, allow=True)
    real_post = proxy.httpx.post
    state = {'first': True}

    def flaky(url, json=None, headers=None, timeout=None):
        if state['first']:
            state['first'] = False
            calls.append({'url': url, 'headers': headers})
            raise proxy.httpx.ConnectTimeout('timeout')
        return real_post(url, json=json, headers=headers, timeout=timeout)

    monkeypatch.setattr(proxy.httpx, 'post', flaky)
    result = proxy._post_json_resilient(PROVIDERS[0], _auth(PROVIDERS[0]),
                                        '/chat/completions', {})
    assert result.status_code == 200
    # primeira tentativa (falhou) + segunda (delegada ao fake) = 2 registros
    assert [call['url'].split('/v1')[0] for call in calls] == [
        'https://a.example', 'https://b.example']


def test_last_candidate_error_is_raised(upstream, monkeypatch):
    calls, queue = upstream
    _set_policy(monkeypatch, allow=True, attempts=1)

    def boom(url, json=None, headers=None, timeout=None):
        raise proxy.httpx.ConnectError('sem rede')

    monkeypatch.setattr(proxy.httpx, 'post', boom)
    with pytest.raises(Exception):
        proxy._post_json_resilient(PROVIDERS[0], _auth(PROVIDERS[0]), '/chat/completions', {})


# ─── candidatos ────────────────────────────────────────────────────────────

def test_candidates_respect_attempt_limit(upstream, monkeypatch):
    calls, queue = upstream
    _set_policy(monkeypatch, allow=True, attempts=2)
    attempts = proxy._fallback_candidates(PROVIDERS[0], '/chat/completions',
                                          _auth(PROVIDERS[0]))
    assert [p['name'] for p, _a, _u in attempts] == ['A', 'B']


def test_candidate_without_credentials_is_skipped(upstream, monkeypatch):
    calls, queue = upstream
    _set_policy(monkeypatch, allow=True, attempts=3)

    def resolve(provider):
        if provider['name'] == 'B':
            raise oauth.MissingCredentials('B', 'chatgpt')
        return _auth(provider)

    monkeypatch.setattr(proxy, '_resolve', resolve)
    attempts = proxy._fallback_candidates(PROVIDERS[0], '/chat/completions',
                                          _auth(PROVIDERS[0]))
    assert [p['name'] for p, _a, _u in attempts] == ['A', 'C']


def test_disabled_provider_is_not_a_candidate(upstream, monkeypatch):
    calls, queue = upstream
    providers = [dict(PROVIDERS[0]), {**PROVIDERS[1], 'enabled': False}, dict(PROVIDERS[2])]
    monkeypatch.setattr(proxy.cfg, 'get_providers', lambda: providers)
    _set_policy(monkeypatch, allow=True, attempts=3)
    attempts = proxy._fallback_candidates(providers[0], '/chat/completions', _auth(providers[0]))
    assert [p['name'] for p, _a, _u in attempts] == ['A', 'C']


def test_ambiguous_duplicate_providers_keep_the_request_single(upstream, monkeypatch):
    """Nomes homônimos com destinos diferentes: resolve_order levanta, e o
    proxy segue com o provedor escolhido em vez de adivinhar."""
    calls, queue = upstream
    providers = [
        {'name': 'A', 'base_url': 'https://a1.example/v1'},
        {'name': 'A', 'base_url': 'https://a2.example/v1'},
    ]
    monkeypatch.setattr(proxy.cfg, 'get_providers', lambda: providers)
    _set_policy(monkeypatch, allow=True, attempts=3)
    attempts = proxy._fallback_candidates(providers[0], '/chat/completions', _auth(providers[0]))
    assert len(attempts) == 1
    assert attempts[0][2] == 'https://a1.example/v1/chat/completions'
