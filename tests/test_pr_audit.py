"""Auditoria do PR: segredo, teste removido e publicação, com evidência do git."""
import json

from scripts import pr_audit as pa


def test_secret_patterns_are_specific():
    """Falso positivo custa revisão manual: cada padrão tem de casar só o formato real."""
    assert any(p.search('sk-ant-api03-' + 'a' * 30) for _, p in pa.SEGREDOS)
    assert any(p.search('ghp_' + 'b' * 36) for _, p in pa.SEGREDOS)
    assert any(p.search('AKIA' + 'C' * 16) for _, p in pa.SEGREDOS)
    assert any(p.search('-----BEGIN RSA PRIVATE KEY-----') for _, p in pa.SEGREDOS)

    for texto in ('sk-curto', 'ghp_123', 'AKIA123', 'chave qualquer', ''):
        assert not any(p.search(texto) for _, p in pa.SEGREDOS), texto


def test_secrets_scan_only_counts_added_lines(monkeypatch, tmp_path):
    diff = '\n'.join([
        '+++ b/ai_bridge/x.py',
        '+token = "sk-ant-api03-' + 'd' * 30 + '"',
        '-antigo = "ghp_' + 'e' * 36 + '"',   # linha removida não conta
    ])
    monkeypatch.setattr(pa, '_git', lambda *a, **k: (0, diff))
    achados = pa.segredos(tmp_path)
    assert achados['ok'] is False
    assert [item['kind'] for item in achados['findings']] == ['anthropic']


def test_forbidden_credential_files_are_flagged(monkeypatch, tmp_path):
    diff = '+++ b/.env\n+SOME_TOKEN=sk-ant-api03-' + 'f' * 30 + '\n'
    monkeypatch.setattr(pa, '_git', lambda *a, **k: (0, diff))
    achados = pa.segredos(tmp_path)
    assert '.env' in achados['forbidden_files']


def test_removed_test_detected(monkeypatch, tmp_path):
    diff = '\n'.join([
        '+++ b/tests/test_x.py',
        '-def test_que_guardava_comportamento():',
        '-    assert 1 == 1',
    ])
    monkeypatch.setattr(pa, '_git', lambda *a, **k: (0, diff))
    resultado = pa.testes_afrouxados(tmp_path)
    assert resultado['test_functions_removed'][0]['test'] == 'test_que_guardava_comportamento'
    assert resultado['ok'] is False


def test_new_skip_detected(monkeypatch, tmp_path):
    diff = '\n'.join([
        '+++ b/tests/test_y.py',
        '+@pytest.mark.skipif(True, reason="qualquer")',
    ])
    monkeypatch.setattr(pa, '_git', lambda *a, **k: (0, diff))
    resultado = pa.testes_afrouxados(tmp_path)
    assert resultado['new_skips']
    assert resultado['ok'] is False


def test_assert_replacement_is_reported_not_condemned(monkeypatch, tmp_path):
    """Assert trocado por outro mais forte aparece na lista, mas não é teste removido."""
    diff = '\n'.join([
        '+++ b/tests/test_z.py',
        '-        assert result["input"] == {}',
        '+        assert result["input"] == {"_unparsed_arguments": "NOT JSON"}',
    ])
    monkeypatch.setattr(pa, '_git', lambda *a, **k: (0, diff))
    resultado = pa.testes_afrouxados(tmp_path)
    assert resultado['asserts_removed']
    assert resultado['test_functions_removed'] == []


def test_audit_reports_risks_and_never_claims_approval(monkeypatch, tmp_path):
    monkeypatch.setattr(pa, 'resumo', lambda r, b=pa.BASE_PADRAO: {
        'base': 'main', 'head': 'abc1234', 'commits': 3, 'shortstat': '3 files changed',
        'files': 3, 'added_or_modified': [], 'deleted_files': [], 'merge_commits': []})
    monkeypatch.setattr(pa, 'segredos', lambda r, b=pa.BASE_PADRAO: {
        'ok': True, 'findings': [], 'forbidden_files': []})
    monkeypatch.setattr(pa, 'testes_afrouxados', lambda r, b=pa.BASE_PADRAO: {
        'test_functions_removed': [], 'asserts_removed': [], 'new_skips': [], 'ok': True})
    monkeypatch.setattr(pa, 'publicacao', lambda r: {'branch': 'feat/x',
                                                     'tags_at_head': [], 'dirty': False})

    payload = pa.audit(tmp_path)
    assert payload['schema'] == pa.SCHEMA
    assert payload['risks'] == []
    linhas = pa.as_lines(payload)
    assert 'nenhum' in linhas[-1]
    assert json.dumps(payload)          # serializável
