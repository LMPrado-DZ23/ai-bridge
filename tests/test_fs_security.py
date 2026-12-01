"""R1/R2 — permissão restrita ao dono: chmod não basta no Windows."""
from ai_bridge import fs_security as fs


def test_restrict_reports_missing_file(tmp_path):
    resultado = fs.restrict_to_owner(tmp_path / 'nao-existe')
    assert resultado['ok'] is False
    assert 'não existe' in resultado['error']


def test_owner_only_reports_missing_file(tmp_path):
    assert fs.owner_only(tmp_path / 'nao-existe')['ok'] is False


def test_posix_uses_chmod(monkeypatch, tmp_path):
    """O host pode ser Windows; o que se testa é a chamada e o veredito, não os bits reais."""
    arquivo = tmp_path / 'segredo'
    arquivo.write_text('x', encoding='utf-8')
    monkeypatch.setattr(fs.sys, 'platform', 'linux')
    chamadas = []
    monkeypatch.setattr(fs.os, 'chmod', lambda caminho, modo: chamadas.append(modo))

    resultado = fs.restrict_to_owner(arquivo)
    assert resultado == {'ok': True, 'schema': fs.SCHEMA, 'method': 'chmod', 'mode': '0600'}
    assert chamadas == [0o600]


def test_posix_owner_only_reads_mode_bits(monkeypatch, tmp_path):
    arquivo = tmp_path / 'segredo'
    arquivo.write_text('x', encoding='utf-8')
    monkeypatch.setattr(fs.sys, 'platform', 'linux')

    class Stat:
        def __init__(self, modo):
            self.st_mode = modo

    monkeypatch.setattr(fs.Path, 'stat', lambda self, **k: Stat(0o100600))
    assert fs.owner_only(arquivo)['ok'] is True

    monkeypatch.setattr(fs.Path, 'stat', lambda self, **k: Stat(0o100644))
    assert fs.owner_only(arquivo)['ok'] is False


def test_windows_calls_icacls_with_inheritance_removal(monkeypatch, tmp_path):
    arquivo = tmp_path / 'segredo'
    arquivo.write_text('x', encoding='utf-8')
    chamadas = []

    def fake_run(comando):
        chamadas.append(comando)
        return 0, 'arquivo processado'

    monkeypatch.setattr(fs.sys, 'platform', 'win32')
    monkeypatch.setattr(fs.shutil, 'which', lambda nome: r'C:\\Windows\\System32\\icacls.exe')
    monkeypatch.setattr(fs, '_owner', lambda: 'PC\\dono')
    monkeypatch.setattr(fs, '_run', fake_run)

    resultado = fs.restrict_to_owner(arquivo)
    assert resultado['method'] == 'icacls'
    assert resultado['owner'] == 'PC\\dono'
    comando = chamadas[0]
    assert '/inheritance:r' in comando
    assert 'PC\\dono:F' in comando


def test_windows_failure_is_reported_not_hidden(monkeypatch, tmp_path):
    arquivo = tmp_path / 'segredo'
    arquivo.write_text('x', encoding='utf-8')
    monkeypatch.setattr(fs.sys, 'platform', 'win32')
    monkeypatch.setattr(fs.shutil, 'which', lambda nome: r'C:\\Windows\\System32\\icacls.exe')
    monkeypatch.setattr(fs, '_owner', lambda: 'PC\\dono')
    monkeypatch.setattr(fs, '_run', lambda comando: (1, 'acesso negado'))
    resultado = fs.restrict_to_owner(arquivo)
    assert resultado['ok'] is False
    assert 'acesso negado' in resultado['error']


def test_owner_only_rejects_shared_acl(monkeypatch, tmp_path):
    arquivo = tmp_path / 'segredo'
    arquivo.write_text('x', encoding='utf-8')
    monkeypatch.setattr(fs.sys, 'platform', 'win32')
    monkeypatch.setattr(fs.shutil, 'which', lambda nome: r'C:\\Windows\\System32\\icacls.exe')
    monkeypatch.setattr(fs, '_owner', lambda: 'PC\\dono')

    compartilhado = '\n'.join([
        'C:\\segredo PC\\dono:(F)',
        '         BUILTIN\\Usuários:(I)(RX)',
    ])
    monkeypatch.setattr(fs, '_run', lambda comando: (0, compartilhado))
    resultado = fs.owner_only(arquivo)
    assert resultado['ok'] is False
    assert resultado['entries'] == 2

    so_dono = 'C:\\segredo PC\\dono:(F)\n  Rótulo Obrigatório\\Nível Obrigatório Baixo:(I)(NW)'
    monkeypatch.setattr(fs, '_run', lambda comando: (0, so_dono))
    assert fs.owner_only(arquivo)['ok'] is True


def test_acl_parser_ignores_noise_lines(monkeypatch, tmp_path):
    texto = '\n'.join([
        'arquivo processado: C:\\x',
        'Processados com sucesso 1 arquivos',
        '',
        'C:\\x PC\\dono:(F)',
    ])
    assert fs._aces(texto) == ['C:\\x PC\\dono:(F)']


def test_secret_file_is_removed_when_restriction_fails(monkeypatch, tmp_path):
    """Sem permissão restrita, o segredo não pode permanecer no disco."""
    from ai_bridge import proxy_auth as pa

    monkeypatch.setenv(pa.TOKENS_ENV, str(tmp_path / 'tokens.json'))
    monkeypatch.setattr(pa, 'client_dir', lambda: tmp_path / 'clientes')
    monkeypatch.setattr(fs, 'restrict_to_owner',
                        lambda caminho: {'ok': False, 'error': 'sem permissão'})

    try:
        pa.client_token('claude-code')
    except RuntimeError as exc:
        assert 'restringir' in str(exc)
    else:                                   # pragma: no cover - falha do teste
        raise AssertionError('deveria recusar quando a restrição falha')

    assert not (tmp_path / 'clientes' / 'claude-code.token').exists()
    assert pa.listing() == [] or all(item['state'] != 'active' for item in pa.listing())


def test_falls_back_to_chmod_when_icacls_is_missing(monkeypatch, tmp_path):
    """Plataforma falsa (testes trocam sys.platform) não pode virar chamada a icacls."""
    arquivo = tmp_path / 'segredo'
    arquivo.write_text('x', encoding='utf-8')
    monkeypatch.setattr(fs.sys, 'platform', 'win32')
    monkeypatch.setattr(fs.shutil, 'which', lambda nome: None)
    chamadas = []
    monkeypatch.setattr(fs.os, 'chmod', lambda caminho, modo: chamadas.append(modo))

    resultado = fs.restrict_to_owner(arquivo)
    assert resultado['method'] == 'chmod'
    assert chamadas == [0o600]


def test_broken_path_does_not_crash_detection(monkeypatch, tmp_path):
    """Windows sem PATH faz shutil.which estourar; a detecção não pode derrubar o app."""
    arquivo = tmp_path / 'segredo'
    arquivo.write_text('x', encoding='utf-8')
    monkeypatch.setattr(fs.sys, 'platform', 'win32')

    def which_quebrado(nome):
        raise AttributeError("'NoneType' object has no attribute 'NeedCurrentDirectoryForExePath'")

    monkeypatch.setattr(fs.shutil, 'which', which_quebrado)
    monkeypatch.setattr(fs.os, 'chmod', lambda caminho, modo: None)

    resultado = fs.restrict_to_owner(arquivo)
    assert resultado['method'] == 'chmod'
    assert resultado['ok'] is True


def test_doctor_reports_secret_posture(monkeypatch, tmp_path):
    """A proteção tem de ser visível: doctor diz se cada segredo está restrito."""
    from ai_bridge import cli, proxy_auth, task_results

    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(tmp_path / 'tokens.json'))
    monkeypatch.setenv(task_results.RESULTS_ENV, str(tmp_path / 'results.db'))
    monkeypatch.setenv(task_results.KEY_ENV, str(tmp_path / 'results.key'))

    proxy_auth.create('doctor', scopes=['inference'])
    estado = cli._secrets_posture()
    rotulos = [item['what'] for item in estado['items']]
    assert 'cofre de tokens' in rotulos
    assert 'chave de resultados' in rotulos
    assert 'segredos de cliente' in rotulos
    cofre = next(item for item in estado['items'] if item['what'] == 'cofre de tokens')
    assert cofre['exists'] is True
    # Em diretório temporário o sandbox pode recusar alterar ACL; o que não pode
    # acontecer é o relatório mentir: sem restrição, tem de haver motivo visível.
    assert isinstance(cofre['owner_only'], bool)
    if cofre['owner_only'] is False:
        assert cofre.get('detail')
    assert isinstance(estado['all_owner_only'], bool)


def test_doctor_flags_unrestricted_secret(monkeypatch, tmp_path):
    from ai_bridge import cli, proxy_auth

    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(tmp_path / 'tokens.json'))
    proxy_auth.create('inseguro', scopes=['inference'])
    monkeypatch.setattr('ai_bridge.fs_security.owner_only',
                        lambda caminho: {'ok': False, 'error': 'ACL compartilhada'})
    estado = cli._secrets_posture()
    assert estado['all_owner_only'] is False
