"""Handoff portátil (F5): redaction, hash, limites e consentimento de destino."""
import json
import subprocess
from pathlib import Path

import pytest

from ai_bridge import context_exchange as cx


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=t@t',
                    '-c', 'user.name=t', *args], check=True)


@pytest.fixture
def repo(tmp_path):
    """Repo descartável com `app.py` comitado e **modificado** (diff real)."""
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / 'app.py').write_text('def soma(a, b):\n    return a + b\n', encoding='utf-8')
    _git(tmp_path, 'add', 'app.py')
    _git(tmp_path, 'commit', '-q', '-m', 'base')
    (tmp_path / 'app.py').write_text('def soma(a, b):\n    return a - b\n', encoding='utf-8')
    return tmp_path


def _track_new_file(repo, name, content):
    """`git diff` não vê arquivo não rastreado; marca intenção de adicionar."""
    (repo / name).write_text(content, encoding='utf-8')
    _git(repo, 'add', '-N', name)


# ─── redaction ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize('secret', [
    'sk-abcdefghijklmnopqrstuvwxyz012345',
    'sk-ant-abcdefghijklmnopqrstuvwxyz012345',
    'ghp_0123456789abcdefghijABCDEFGHIJ012345',
    'AKIAIOSFODNN7EXAMPLE',
    '-----BEGIN RSA PRIVATE KEY-----\nMIIEabc\n-----END RSA PRIVATE KEY-----',
])
def test_known_credentials_are_redacted(secret):
    assert 'REDACTED' in cx.redact(f'valor: {secret}')


@pytest.mark.parametrize('line', [
    'API_KEY=abcdef1234567890',
    'api_key: abcdef1234567890',
    'PASSWORD=hunter2hunter2',
    '{"token": "abcdef1234567890"}',
    'Authorization: Bearer abcdef1234567890abcd',
    'postgres://usuario:senha@host/db',
])
def test_credential_shapes_are_redacted(line):
    cleaned = cx.redact(line)
    assert 'REDACTED' in cleaned
    assert 'abcdef1234567890' not in cleaned
    assert 'hunter2hunter2' not in cleaned
    assert 'senha' not in cleaned


def test_ordinary_code_is_not_mangled():
    text = 'def tokenize(x):\n    return x.split()\n'
    assert cx.redact(text) == text


def test_home_path_becomes_tilde(repo):
    """O handoff não deve carregar o caminho do usuário.

    `tmp_path` não fica sob o home no CI (é `/tmp/pytest-*`), então o teste
    precisa montar um caminho que realmente esteja dentro dele.
    """
    inside_home = str(Path.home() / 'projetos' / 'app.py')
    payload = cx.build('objetivo', repo, decisions=[inside_home])
    rendered = json.dumps(payload['decisions'])
    assert str(Path.home()) not in rendered
    assert rendered.startswith('["~')            # separador é o do sistema
    assert 'projetos' in rendered and 'app.py' in rendered
    assert 'Users' not in rendered and 'home' not in rendered


# ─── build / validate ──────────────────────────────────────────────────────

def test_build_produces_a_valid_signed_handoff(repo):
    payload = cx.build('corrigir soma', repo,
                       decisions=['usar + em vez de -'],
                       pending=['rodar testes'], tests=['pytest -q'],
                       references=['issue 42'])
    assert payload['schema'] == cx.SCHEMA
    assert payload['base_sha']
    assert 'return a - b' in payload['diff']
    assert cx.validate(payload) is payload
    assert payload['sha256'] == cx.digest(payload)


def test_roundtrip_through_json(repo):
    payload = cx.build('objetivo', repo)
    restored = cx.from_json(cx.to_json(payload))
    assert restored['sha256'] == payload['sha256']


def test_tampering_is_detected(repo):
    payload = cx.build('objetivo', repo)
    payload['decisions'] = ['decisão inserida']
    with pytest.raises(ValueError, match='hash não confere'):
        cx.validate(payload)


def test_missing_required_field_is_rejected(repo):
    payload = cx.build('objetivo', repo)
    payload.pop('base_sha')
    with pytest.raises(ValueError, match='obrigatórios'):
        cx.validate(payload)


def test_wrong_schema_is_rejected(repo):
    payload = cx.build('objetivo', repo)
    payload['schema'] = 'outro/v1'
    with pytest.raises(ValueError, match='schema'):
        cx.validate(payload)


def test_empty_objective_is_rejected(repo):
    with pytest.raises(ValueError, match='objetivo'):
        cx.build('   ', repo)


def test_handoff_with_credential_is_refused_on_validate(repo):
    payload = cx.build('objetivo', repo)
    payload['decisions'] = ['api_key=sk-abcdefghijklmnopqrstuvwxyz012345']
    payload['sha256'] = cx.digest(payload)          # hash coerente, conteúdo sujo
    with pytest.raises(ValueError, match='credencial'):
        cx.validate(payload)


# ─── limites ───────────────────────────────────────────────────────────────

def test_diff_is_truncated_with_an_explicit_flag(repo):
    _track_new_file(repo, 'grande.txt', 'linha\n' * 40_000)
    payload = cx.build('objetivo', repo)
    assert payload['diff_truncated'] is True
    assert len(payload['diff'].encode('utf-8')) <= cx.MAX_DIFF_BYTES


def test_handoff_above_the_limit_is_refused(repo):
    with pytest.raises(ValueError, match='limite'):
        cx.build('objetivo', repo,
                 decisions=['x' * cx.MAX_BYTES])


def test_allowed_files_restricts_the_diff(repo):
    _track_new_file(repo, 'outro.py', 'print(1)\n')
    payload = cx.build('objetivo', repo, allowed_files=['app.py'])
    assert 'app.py' in payload['diff']
    assert 'outro.py' not in payload['diff']


def test_lists_are_capped():
    payload = cx.build('objetivo', '.', decisions=[f'd{i}' for i in range(500)])
    assert len(payload['decisions']) <= cx.MAX_LIST_ITEMS


# ─── consentimento de destino ──────────────────────────────────────────────

def test_destination_requires_consent(repo):
    payload = cx.build('objetivo', repo)
    with pytest.raises(PermissionError, match='consentimento'):
        cx.for_destination(payload, 'codex')


def test_destination_must_be_in_the_allowlist(repo):
    payload = cx.build('objetivo', repo)
    with pytest.raises(PermissionError, match='não autorizado'):
        cx.for_destination(payload, 'codex', consent=True, allowed=['claude'])
    allowed = cx.for_destination(payload, 'claude', consent=True, allowed=['claude'])
    assert allowed['destination'] == 'claude'
    assert cx.validate(allowed) is allowed


def test_destination_change_updates_the_hash(repo):
    payload = cx.build('objetivo', repo)
    sent = cx.for_destination(payload, 'claude', consent=True)
    assert sent['sha256'] != payload['sha256']


def test_empty_destination_is_rejected(repo):
    payload = cx.build('objetivo', repo)
    with pytest.raises(ValueError, match='destino'):
        cx.for_destination(payload, '  ', consent=True)


# ─── resumo ────────────────────────────────────────────────────────────────

def test_summary_never_includes_the_diff(repo):
    payload = cx.build('objetivo', repo)
    summary = cx.summary(payload)
    assert 'diff' not in summary
    assert summary['diff_bytes'] > 0
    assert summary['sha256'] == payload['sha256']


def test_build_without_diff_still_validates(repo):
    payload = cx.build('objetivo', repo, include_diff=False)
    assert payload['diff'] == ''
    assert cx.validate(payload) is payload


# ─── invariantes de round-trip (round 19) ───────────────────────────────

def test_roundtrip_preserves_the_digest(repo):
    payload = cx.build('objetivo', repo, decisions=['a'], pending=['b'])
    restored = cx.from_json(cx.to_json(payload))
    assert restored['sha256'] == payload['sha256']
    assert cx.canonical(restored) == cx.canonical(payload)


def test_redaction_is_idempotent():
    text = 'chave sk-ant-abcdefgh token=xyz Bearer abc.def'
    once = cx.redact(text)
    assert cx.redact(once) == once


def test_truncation_flag_survives_the_roundtrip(repo):
    """Diff acima do limite é cortado com sinal explícito, e o sinal persiste."""
    bulky = repo / 'bulky.py'
    bulky.write_text('inicio = 0\n', encoding='utf-8')
    _git(repo, 'add', 'bulky.py')
    _git(repo, 'commit', '-q', '-m', 'bulky')
    # O diff de trabalho só mostra o que mudou depois do commit.
    bulky.write_text('\n'.join(f'linha_{i} = {i}' for i in range(20_000)) + '\n',
                     encoding='utf-8')
    payload = cx.build('objetivo', repo)
    assert payload['diff_truncated'] is True
    restored = cx.from_json(cx.to_json(payload))
    assert restored['diff_truncated'] is True
    assert restored['objective'] == 'objetivo'
