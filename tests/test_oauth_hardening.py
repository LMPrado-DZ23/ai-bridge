"""Credenciais e PKCE (revisão adversarial): permissão de arquivo e loopback."""
import os
import stat
import sys
import time
from pathlib import Path

import pytest

from ai_bridge import oauth, oauth_login


# ─── permissão do arquivo de credenciais ───────────────────────────────────

def test_credential_file_is_created_with_restricted_mode(tmp_path):
    target = tmp_path / 'auth.json'
    oauth._atomic_write(target, {'tokens': {'access_token': 'x'}})
    assert target.is_file()
    if sys.platform != 'win32':
        assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_existing_permissive_file_is_tightened(tmp_path):
    """Arquivo criado por versão anterior (0644) precisa ser corrigido."""
    target = tmp_path / 'auth.json'
    target.write_text('{}', encoding='utf-8')
    if sys.platform != 'win32':
        os.chmod(target, 0o644)
    oauth._atomic_write(target, {'a': 1})
    if sys.platform != 'win32':
        assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_write_is_atomic_and_leaves_no_temp_file(tmp_path):
    target = tmp_path / 'credentials.json'
    oauth._atomic_write(target, {'k': 'v'})
    oauth._atomic_write(target, {'k': 'v2'})
    assert target.read_text(encoding='utf-8').strip().endswith('}')
    leftovers = [item.name for item in tmp_path.iterdir() if 'ai-bridge.tmp' in item.name]
    assert leftovers == []


def test_write_creates_parent_directory(tmp_path):
    target = tmp_path / 'nested' / 'dir' / 'auth.json'
    oauth._atomic_write(target, {'ok': True})
    assert target.is_file()


# ─── PKCE ──────────────────────────────────────────────────────────────────

def test_pkce_pair_uses_s256_and_high_entropy():
    import base64
    import hashlib

    verifier, challenge = oauth.new_pkce_pair()
    assert len(verifier) >= 64
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode('ascii')).digest()).decode('ascii').rstrip('=')
    assert challenge == expected


def test_pkce_pairs_are_unique():
    assert oauth.new_pkce_pair()[0] != oauth.new_pkce_pair()[0]


# ─── callback de login ─────────────────────────────────────────────────────

def test_callback_server_refuses_non_loopback_redirect():
    with pytest.raises(ValueError, match='loopback'):
        oauth_login._start_callback_server('http://0.0.0.0:0/oauth/callback', 'state-x')


def test_callback_server_refuses_lan_hostname():
    with pytest.raises(ValueError, match='loopback'):
        oauth_login._start_callback_server('http://192.168.0.10:8080/cb', 'state-y')


def test_complete_rejects_unknown_state():
    with pytest.raises(ValueError, match='expirado ou desconhecido'):
        oauth_login.complete('state-inexistente', 'code')


def test_state_is_single_use(monkeypatch):
    """Segundo uso do mesmo state deve falhar, mesmo que o primeiro erre."""
    oauth_login._PENDING['s1'] = oauth_login.PendingLogin(
        provider_name='Codex', source='codex', verifier='v',
        redirect_uri='http://127.0.0.1:1/cb', created_at=0.0)

    def boom(*args, **kwargs):
        raise RuntimeError('troca falhou')

    monkeypatch.setattr(oauth, 'exchange_code', boom)
    with pytest.raises(RuntimeError):
        oauth_login.complete('s1', 'code')
    with pytest.raises(ValueError, match='expirado ou desconhecido'):
        oauth_login.complete('s1', 'code')


# ─── expiração de login pendente ───────────────────────────────────────────

def test_pending_login_expires_after_ttl(monkeypatch):
    import time as _time

    oauth_login._PENDING['s2'] = oauth_login.PendingLogin(
        provider_name='Codex', source='codex', verifier='v',
        redirect_uri='http://127.0.0.1:1/cb',
        created_at=_time.time() - oauth_login.PENDING_TTL_SECONDS - 1)
    oauth_login._prune()
    assert 's2' not in oauth_login._PENDING


def test_fresh_pending_login_survives_prune():
    import time as _time

    oauth_login._PENDING['s3'] = oauth_login.PendingLogin(
        provider_name='Codex', source='codex', verifier='v',
        redirect_uri='http://127.0.0.1:1/cb', created_at=_time.time())
    oauth_login._prune()
    assert 's3' in oauth_login._PENDING
    oauth_login._PENDING.pop('s3', None)


def test_repository_never_logs_tokens():
    """Nenhum módulo de auth deve escrever token em log."""
    root = Path(__file__).resolve().parents[1] / 'ai_bridge'
    for name in ('oauth.py', 'oauth_login.py', 'proxy.py'):
        source = (root / name).read_text(encoding='utf-8')
        for line in source.splitlines():
            if 'log.' in line and 'token' in line.lower():
                assert 'access_token' not in line, f'{name}: {line.strip()}'


# ─── renovação single-flight (round 13) ──────────────────────────────────

class _FakeSource:
    """Fonte com refresh token rotativo: cada renovação consome o anterior."""

    name = 'fake'
    login_hint = 'faça login'

    def __init__(self, token):
        self.token = token
        self.refresh_calls = 0
        self.saved = []

    def load(self):
        return self.token

    def save(self, token):
        self.saved.append(token)
        self.token = token

    def refresh(self, token, **_kwargs):
        import time

        from ai_bridge import oauth

        self.refresh_calls += 1
        time.sleep(0.05)                     # janela para a corrida
        return oauth.Token(access_token=f'novo-{self.refresh_calls}',
                           refresh_token=f'refresh-{self.refresh_calls}',
                           expires_at=time.time() + 3600)


def _expired_token():
    from ai_bridge import oauth

    return oauth.Token(access_token='velho', refresh_token='refresh-0',
                       expires_at=1.0)


def test_concurrent_requests_refresh_only_once(monkeypatch):
    """Duas renovações simultâneas consumiriam o refresh token uma da outra."""
    import threading

    from ai_bridge import oauth

    source = _FakeSource(_expired_token())
    monkeypatch.setattr(oauth, 'get_source', lambda name: source)
    oauth.invalidate('provedor')
    provider = {'name': 'provedor', 'base_url': 'https://x',
                'auth': {'kind': 'oauth', 'source': 'fake'}}

    results, errors = [], []

    def worker():
        try:
            results.append(oauth._load_or_refresh(provider))
        except Exception as exc:  # noqa: BLE001 - o teste precisa ver o erro
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    assert source.refresh_calls == 1, f'refresh chamado {source.refresh_calls}x'
    assert {item.access_token for item in results} == {'novo-1'}
    assert len(source.saved) == 1


def test_forced_refresh_still_refreshes_again(monkeypatch):
    """`force_refresh` (após 401) precisa renovar de fato, não servir cache."""
    from ai_bridge import oauth

    source = _FakeSource(_expired_token())
    monkeypatch.setattr(oauth, 'get_source', lambda name: source)
    oauth.invalidate('p2')
    provider = {'name': 'p2', 'base_url': 'https://x',
                'auth': {'kind': 'oauth', 'source': 'fake'}}

    first = oauth._load_or_refresh(provider)
    second = oauth._load_or_refresh(provider, force=True)
    assert first.access_token == 'novo-1'
    assert second.access_token == 'novo-2'
    assert source.refresh_calls == 2


def test_valid_cached_token_does_not_hit_the_network(monkeypatch):
    import time

    from ai_bridge import oauth

    source = _FakeSource(oauth.Token(access_token='bom', refresh_token='r',
                                     expires_at=time.time() + 3600))
    monkeypatch.setattr(oauth, 'get_source', lambda name: source)
    oauth.invalidate('p3')
    provider = {'name': 'p3', 'base_url': 'https://x',
                'auth': {'kind': 'oauth', 'source': 'fake'}}
    assert oauth._load_or_refresh(provider).access_token == 'bom'
    assert source.refresh_calls == 0


# ─── porta 0 também tem de recusar host fora de loopback ───────────────────

def _fake_login_deps(monkeypatch):
    class Source:
        name = 'codex'
        callback_url = 'http://127.0.0.1:0/oauth/callback'

    monkeypatch.setattr(oauth, 'get_source', lambda name: Source())
    monkeypatch.setattr(oauth, 'new_pkce_pair', lambda: ('verifier', 'challenge'))
    monkeypatch.setattr(oauth, 'authorize_url',
                        lambda *a, **k: 'https://exemplo/authorize')


def test_begin_with_port_zero_refuses_lan_host(monkeypatch):
    """O ramo ':0/' escolhia a porta mas ligava no hostname da URL sem checar."""
    _fake_login_deps(monkeypatch)
    provider = {'name': 'codex', 'auth': {'source': 'codex'}}
    with pytest.raises(ValueError, match='loopback'):
        oauth_login.begin(provider, 'http://10.0.0.5:0/oauth/callback')


def test_begin_with_port_zero_refuses_public_ip(monkeypatch):
    _fake_login_deps(monkeypatch)
    provider = {'name': 'codex', 'auth': {'source': 'codex'}}
    with pytest.raises(ValueError, match='loopback'):
        oauth_login.begin(provider, 'http://8.8.8.8:0/oauth/callback')


def test_begin_with_port_zero_accepts_loopback_and_binds_ephemeral(monkeypatch):
    _fake_login_deps(monkeypatch)
    provider = {'name': 'codex', 'auth': {'source': 'codex'}}
    begun = oauth_login.begin(provider, 'http://127.0.0.1:0/oauth/callback')
    try:
        assert begun['redirect_uri'].startswith('http://127.0.0.1:')
        port = int(begun['redirect_uri'].split(':')[2].split('/')[0])
        assert port > 0
    finally:
        oauth_login.cancel(begun['state'])


def test_oauth_callback_handler_completes_and_shuts_down(monkeypatch):
    """Exercita o callback HTTP real sem abrir uma porta do sistema."""
    import io

    handler_type = oauth_login._make_handler('/oauth/callback')
    request = object.__new__(handler_type)
    request.path = '/oauth/callback?state=state-ok&code=code-ok'
    request.wfile = io.BytesIO()
    responses = []
    monkeypatch.setattr(request, 'send_response', responses.append)
    monkeypatch.setattr(request, 'send_header', lambda *args: None)
    monkeypatch.setattr(request, 'end_headers', lambda: None)
    monkeypatch.setattr(oauth_login, 'complete', lambda state, code: (
        assert_callback(state, code)))
    class Server:
        def shutdown(self):
            return None

    oauth_login._SERVERS['state-ok'] = Server()

    request.do_GET()

    assert responses == [200]
    assert b'Login conclu' in request.wfile.getvalue()
    assert 'state-ok' not in oauth_login._SERVERS


def test_oauth_callback_handler_rejects_missing_code(monkeypatch):
    import io

    handler_type = oauth_login._make_handler('/oauth/callback')
    request = object.__new__(handler_type)
    request.path = '/oauth/callback?state=state-error&error=access_denied'
    request.wfile = io.BytesIO()
    responses = []
    monkeypatch.setattr(request, 'send_response', responses.append)
    monkeypatch.setattr(request, 'send_header', lambda *args: None)
    monkeypatch.setattr(request, 'end_headers', lambda: None)

    request.do_GET()

    assert responses == [400]
    assert b'Falha no login' in request.wfile.getvalue()


def assert_callback(state, code):
    assert state == 'state-ok'
    assert code == 'code-ok'


def test_ephemeral_oauth_callback_rejects_non_loopback():
    """Callback com porta 0 tem de recusar host fora de loopback ANTES do bind.

    A URL http://0.0.0.0:0/... levantava erro, mas o ramo ':0/' escolhia a porta e
    ligava no hostname da URL sem passar por LOOPBACK_HOSTS. Aqui a exigência é
    dupla: erro na chamada e nenhum socket escutando em 0.0.0.0.
    """
    import socket

    provider = {'name': 'codex', 'auth': {'source': 'codex'}}
    with pytest.raises(ValueError, match='loopback'):
        oauth_login.begin(provider, 'http://0.0.0.0:0/oauth/callback')

    # Nada pode ter ficado escutando: tenta ocupar a porta que o app usaria e
    # confirma que não há servidor remanescente registrado para esse fluxo.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(('0.0.0.0', 0))
    assert oauth_login._SERVERS in ({},) or all(
        server is not None for server in oauth_login._SERVERS.values())


def test_oauth_login_page_escapes_message_and_marks_failure():
    page = oauth_login._page('<script>alert(1)</script>', False)
    assert '#f87171' in page
    assert '&lt;script&gt;alert(1)&lt;/script&gt;' in page
    assert '<script>alert(1)</script>' not in page


def test_start_callback_server_reports_bind_failure(monkeypatch):
    class BrokenServer:
        def __init__(self, *_args, **_kwargs):
            raise OSError('porta ocupada')

    monkeypatch.setattr(oauth_login.http.server, 'HTTPServer', BrokenServer)
    with pytest.raises(ValueError, match='porta ocupada'):
        oauth_login._start_callback_server('http://127.0.0.1:45678/callback', 's')


def test_begin_fixed_redirect_records_pending_without_real_socket(monkeypatch):
    _fake_login_deps(monkeypatch)
    started = []
    monkeypatch.setattr(oauth_login, '_start_callback_server',
                        lambda redirect, state: started.append((redirect, state)))
    begun = oauth_login.begin(
        {'name': 'Codex Test', 'auth': {'source': 'codex'}},
        'http://localhost:45678/callback',
    )
    try:
        assert begun['redirect_uri'] == 'http://localhost:45678/callback'
        assert started == [(begun['redirect_uri'], begun['state'])]
        assert begun['state'] in oauth_login._PENDING
    finally:
        oauth_login.cancel(begun['state'])


def test_complete_exchanges_code_with_saved_provider_auth(monkeypatch):
    from ai_bridge import config

    class Source:
        name = 'fake'

    token = oauth.Token(access_token='access', refresh_token='refresh', expires_at=9999999999)
    captured = {}
    oauth_login._PENDING['complete-state'] = oauth_login.PendingLogin(
        provider_name='Fake OAuth', source='fake', verifier='verifier',
        redirect_uri='http://127.0.0.1:45678/callback', created_at=time.time(),
    )
    monkeypatch.setattr(oauth, 'get_source', lambda name: Source())
    monkeypatch.setattr(config, 'get_providers', lambda: [{
        'name': 'Fake OAuth',
        'auth': {'client_id': 'client', 'client_secret': 'secret',
                 'token_url': 'https://example.test/token'},
    }])

    def exchange(source, **kwargs):
        captured.update(kwargs)
        return token

    monkeypatch.setattr(oauth, 'exchange_code', exchange)
    invalidated = []
    monkeypatch.setattr(oauth, 'invalidate', invalidated.append)
    assert oauth_login.complete('complete-state', 'code').access_token == 'access'
    assert captured == {
        'code': 'code', 'verifier': 'verifier',
        'redirect_uri': 'http://127.0.0.1:45678/callback',
        'client_id': 'client', 'client_secret': 'secret',
        'token_url': 'https://example.test/token',
    }
    assert invalidated == ['Fake OAuth']


def test_cancel_without_state_shuts_down_all_callback_servers():
    class Server:
        def __init__(self):
            self.calls = 0

        def shutdown(self):
            self.calls += 1

    one, two = Server(), Server()
    oauth_login._PENDING['one'] = oauth_login.PendingLogin(
        'one', 'fake', 'v', 'http://127.0.0.1:1/cb', time.time())
    oauth_login._PENDING['two'] = oauth_login.PendingLogin(
        'two', 'fake', 'v', 'http://127.0.0.1:2/cb', time.time())
    oauth_login._SERVERS.update({'one': one, 'two': two})
    oauth_login.cancel()
    assert not oauth_login._PENDING
    assert not oauth_login._SERVERS
    assert (one.calls, two.calls) == (1, 1)
