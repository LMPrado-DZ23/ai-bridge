"""R2 — resultados de tarefa opcionais.

Cobrem o que o R2 exige: consentimento, desligável, retenção, redação, cota,
criptografia em repouso, exclusão individual e em lote, exportação e integridade
depois de "reiniciar" (reabrir o banco).
"""
import json
import sqlite3
import time

import pytest

from ai_bridge import task_results as tr


@pytest.fixture
def ligado(monkeypatch, tmp_path):
    """Liga o armazenamento com limites pequenos e caminhos descartáveis."""
    monkeypatch.setenv('AI_BRIDGE_RESULTS_DB', str(tmp_path / 'results.db'))
    monkeypatch.setenv('AI_BRIDGE_RESULTS_KEY', str(tmp_path / 'results.key'))

    from ai_bridge import config

    config_file = config._config_file()
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(json.dumps({'providers': [], 'settings': {'results': {
        'enabled': True, 'retention_days': 7,
        'max_bytes': 8192, 'max_item_bytes': 4096}}}), encoding='utf-8')
    return tr


def test_storage_is_disabled_by_default(monkeypatch, tmp_path):
    monkeypatch.setenv('AI_BRIDGE_RESULTS_DB', str(tmp_path / 'r.db'))
    monkeypatch.setenv('AI_BRIDGE_RESULTS_KEY', str(tmp_path / 'r.key'))
    assert tr.enabled() is False
    with pytest.raises(tr.ConsentRequired, match='desligado'):
        tr.save('job', 'codex', 'saida', consent=True)


def test_without_consent_nothing_is_written(ligado):
    with pytest.raises(tr.ConsentRequired, match='consentimento'):
        ligado.save('job', 'codex', 'saida', consent=False)
    assert ligado.listing() == []


def test_result_is_stored_encrypted_and_recoverable_after_reopen(ligado):
    registro = ligado.save('job-1', 'codex', 'primeira linha\nsegunda linha', consent=True)
    assert registro['encrypted'] is True

    # "reinício": nova conexão lê o mesmo conteúdo
    lido = ligado.read(registro['id'])
    assert lido['content'] == 'primeira linha\nsegunda linha'
    assert lido['sha256'] == registro['sha256']


def test_plaintext_never_hits_the_database_file(ligado):
    marca = 'conteudo-do-resultado-que-nao-pode-vazar'
    registro = ligado.save('job-1', 'codex', f'texto com {marca}', consent=True)
    bruto = ligado.db_path().read_bytes()
    assert marca.encode() not in bruto
    # mas continua legível pela API (é criptografia, não perda)
    assert marca in ligado.read(registro['id'])['content']


def test_secrets_are_redacted_before_storage(ligado):
    segredo = 'sk-ant-api03-' + 'b' * 40
    registro = ligado.save('job-1', 'codex', f'usando {segredo}', consent=True)
    assert registro['redacted'] is True
    assert segredo not in ligado.read(registro['id'])['content']


def test_retention_expires_entries(ligado):
    antigo = ligado.save('job-1', 'codex', 'velho', consent=True, ttl_days=1)
    with sqlite3.connect(ligado.db_path()) as db:
        db.execute('UPDATE results SET expires_at = ? WHERE id = ?',
                   (time.time() - 60, antigo['id']))
        db.commit()

    assert ligado.listing() == []


def test_quota_refuses_instead_of_silently_dropping(ligado, monkeypatch):
    from ai_bridge import config

    caminho = config._config_file()
    dados = json.loads(caminho.read_text(encoding='utf-8'))
    dados['settings']['results'].update({'max_bytes': 1200, 'max_item_bytes': 800})
    caminho.write_text(json.dumps(dados), encoding='utf-8')

    ligado.save('job-1', 'codex', 'a' * 700, consent=True)
    with pytest.raises(tr.QuotaExceeded, match='cota'):
        ligado.save('job-2', 'codex', 'b' * 700, consent=True)
    # o que já estava gravado continua lá
    assert len(ligado.listing()) == 1


def test_item_above_limit_is_refused(ligado):
    with pytest.raises(tr.ResultsError, match='limite por item'):
        ligado.save('job', 'codex', 'x' * 5000, consent=True)


def test_delete_individual_and_batch(ligado):
    a = ligado.save('job-a', 'codex', 'a', consent=True)
    ligado.save('job-b', 'codex', 'b', consent=True)
    ligado.save('job-c', 'claude', 'c', consent=True)

    assert ligado.delete(a['id']) is True
    assert ligado.delete(a['id']) is False
    assert len(ligado.listing()) == 2

    with pytest.raises(tr.ResultsError, match='--older-than'):
        ligado.delete_batch()
    assert ligado.delete_batch(everything=True) == 2
    assert ligado.listing() == []


def test_export_is_redacted_again(ligado):
    segredo = 'ghp_' + 'c' * 36
    registro = ligado.save('job', 'codex', f'token {segredo}', consent=True)
    exportado = ligado.export(registro['id'])
    assert segredo not in exportado['content']
    assert exportado['schema'] == tr.SCHEMA
    assert exportado['exported_at']


def test_tampered_content_is_detected(ligado):
    registro = ligado.save('job', 'codex', 'conteudo original', consent=True)
    with sqlite3.connect(ligado.db_path()) as db:
        db.execute('UPDATE results SET sha256 = ? WHERE id = ?', ('0' * 64, registro['id']))
        db.commit()
    with pytest.raises(tr.ResultsError, match='hash'):
        ligado.read(registro['id'])


def test_unknown_id_is_reported(ligado):
    with pytest.raises(tr.NotFound):
        ligado.read('nao-existe')


def test_status_never_exposes_content(ligado):
    ligado.save('job', 'codex', 'segredo do job', consent=True)
    estado = ligado.status()
    assert estado['enabled'] is True
    assert estado['counts']['total'] == 1
    assert 'segredo do job' not in json.dumps(estado)


def test_missing_crypto_refuses_instead_of_storing_plaintext(ligado, monkeypatch):
    """Sem `cryptography` o resultado NÃO pode cair para texto claro."""
    import builtins

    real_import = builtins.__import__

    def sem_crypto(nome, *args, **kwargs):
        if nome.startswith('cryptography'):
            raise ModuleNotFoundError("No module named 'cryptography'")
        return real_import(nome, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', sem_crypto)

    with pytest.raises(tr.ResultsError, match='criptografia'):
        ligado.save('job', 'codex', 'nao pode vazar', consent=True)
    assert ligado.listing() == []


def test_expired_result_is_not_readable_by_id(ligado):
    """Retenção é limite duro: vale na leitura, não só no listing."""
    import sqlite3
    import time as _time

    from ai_bridge import task_results as tr

    salvo = ligado.save('job-x', 'codex', 'conteudo', consent=True, ttl_days=1)
    with sqlite3.connect(ligado.db_path()) as db:
        db.execute('UPDATE results SET expires_at = ? WHERE id = ?',
                   (_time.time() - 60, salvo['id']))
        db.commit()
    try:
        tr.read(salvo['id'])
    except tr.NotFound as exc:
        assert 'expirad' in str(exc)
    else:                                  # pragma: no cover - falha do teste
        raise AssertionError('resultado vencido não pode ser legível por id')
    assert all(item['id'] != salvo['id'] for item in tr.listing())


def test_unreadable_key_is_not_silently_replaced(ligado, monkeypatch):
    """Chave ilegível não pode ser sobrescrita: isso destruiria o histórico."""
    from ai_bridge import task_results as tr

    tr._key()                              # cria a chave
    caminho = tr._key_path()

    original = type(caminho).read_bytes

    def leitura_falha(self):
        raise PermissionError('arquivo em uso')

    monkeypatch.setattr(type(caminho), 'read_bytes', leitura_falha)
    try:
        tr._key()
    except tr.ResultsError as exc:
        assert 'não pôde ser lida' in str(exc)
    else:                                  # pragma: no cover - falha do teste
        raise AssertionError('deveria recusar em vez de gerar chave nova')
    assert caminho.exists()
    monkeypatch.setattr(type(caminho), 'read_bytes', original)
    assert len(caminho.read_bytes()) == 32


def test_invalid_sized_key_is_not_overwritten(ligado, monkeypatch):
    from ai_bridge import task_results as tr

    caminho = tr._key_path()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(b'curta')
    try:
        tr._key()
    except tr.ResultsError as exc:
        assert 'tamanho inválido' in str(exc)
    else:                                  # pragma: no cover - falha do teste
        raise AssertionError('deveria recusar chave de tamanho inválido')
    assert caminho.read_bytes() == b'curta'
