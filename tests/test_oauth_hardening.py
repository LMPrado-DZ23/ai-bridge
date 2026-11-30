"""Credenciais e PKCE (revisão adversarial): permissão de arquivo e loopback."""
import os
import stat
import sys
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
