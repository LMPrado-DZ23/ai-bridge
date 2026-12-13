"""R7 — checklist de release: mede, não declara."""
import hashlib
import json

import pytest

from scripts import release_check as rc


def _sha_bytes(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


@pytest.fixture
def raiz(tmp_path):
    (tmp_path / 'release' / 'packages').mkdir(parents=True)
    (tmp_path / 'docs' / 'engineering').mkdir(parents=True)
    return tmp_path


def test_artifacts_match_checksums(raiz):
    alvo = raiz / 'release' / 'ai-bridge-1.0.0-portable-win64.zip'
    alvo.write_bytes(b'conteudo')
    (raiz / 'release' / 'SHA256SUMS.txt').write_text(
        f'{_sha_bytes(b"conteudo")}  {alvo.name}\n', encoding='utf-8')

    resumo = rc.artifacts(raiz)
    assert resumo['ok'] is True
    assert resumo['files'][alvo.name]['ok'] is True


def test_release_dir_can_audit_immutable_candidate(monkeypatch, raiz, tmp_path):
    candidate = tmp_path / 'candidate'
    candidate.mkdir()
    monkeypatch.setenv('AI_BRIDGE_RELEASE_DIR', str(candidate))
    alvo = candidate / 'x.zip'
    alvo.write_bytes(b'candidate')
    (candidate / 'SHA256SUMS.txt').write_text(
        f'{_sha_bytes(b"candidate")}  x.zip\n', encoding='utf-8')

    assert rc.release_dir(raiz) == candidate
    assert rc.artifacts(raiz)['ok'] is True


def test_native_window_uses_newest_run_evidence(raiz):
    old = raiz / '.codex-run' / '2026-12-05' / 'desktop-smoke-final.json'
    new = raiz / '.codex-run' / '2026-12-12' / 'desktop-smoke-installed.json'
    old.parent.mkdir(parents=True)
    new.parent.mkdir(parents=True)
    old.write_text(json.dumps({'ok': False}), encoding='utf-8')
    new.write_text(json.dumps({'ok': True}), encoding='utf-8')
    # Filesystems can have coarse timestamps; make the intended ordering explicit.
    import os
    os.utime(old, (1, 1))
    os.utime(new, (2, 2))
    assert rc.native_window_smoke(raiz)['state'] == 'PASS'


def test_artifacts_detect_tampering(raiz):
    alvo = raiz / 'release' / 'x.zip'
    alvo.write_bytes(b'original')
    (raiz / 'release' / 'SHA256SUMS.txt').write_text(f'{_sha_bytes(b"outro")}  x.zip\n',
                                                     encoding='utf-8')
    resumo = rc.artifacts(raiz)
    assert resumo['ok'] is False
    assert resumo['files']['x.zip']['ok'] is False


def test_sbom_needs_components(raiz):
    (raiz / 'release' / 'sbom.cdx.json').write_text(json.dumps({'bomFormat': 'CycloneDX',
                                                               'components': []}),
                                                    encoding='utf-8')
    assert rc.sbom(raiz)['ok'] is False
    (raiz / 'release' / 'sbom.cdx.json').write_text(json.dumps({'components': [{'name': 'a'}]}),
                                                    encoding='utf-8')
    assert rc.sbom(raiz) == {'ok': True, 'components': 1, 'format': None, 'spec': None}


def test_docs_accept_the_build_sha(raiz):
    for nome in rc.DOCS_WITH_SHA:
        caminho = raiz / nome
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text('Rebuild de hoje no commit `abcdef1`\n', encoding='utf-8')
    (raiz / 'docs' / 'RELEASE_CANDIDATE.md').write_text(
        'Rebuild de 2026-12-01 no commit `abcdef1`\n', encoding='utf-8')

    resultado = rc.docs_cite_head(raiz, 'ffffff9')
    assert resultado['ok'] is True
    assert resultado['reference'] == 'abcdef1'


def test_docs_fail_when_nothing_matches(raiz):
    for nome in rc.DOCS_WITH_SHA:
        caminho = raiz / nome
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text('sem sha nenhum\n', encoding='utf-8')
    (raiz / 'docs' / 'RELEASE_CANDIDATE.md').write_text('sem build\n', encoding='utf-8')
    assert rc.docs_cite_head(raiz, 'ffffff9')['ok'] is False


def test_docs_accept_branch_tip_marker_without_stale_sha(raiz):
    for nome in rc.DOCS_WITH_SHA:
        caminho = raiz / nome
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text('<!-- current-head: branch-tip; current-ci: workflow -->\n', encoding='utf-8')
    resultado = rc.docs_cite_head(raiz, 'ffffff9')
    assert resultado['ok'] is True


def test_publication_ignores_preexisting_release(monkeypatch, raiz):
    def fake_run(comando, cwd):
        if comando[0] == 'gh':
            return 0, json.dumps([{'tagName': 'latest', 'publishedAt': '2026-10-28T10:00:00Z',
                                   'name': 'AI Bridge — Latest Build'}])
        if 'rev-parse' in comando:
            return 0, '86f7895\n'
        return 0, ''

    monkeypatch.setattr(rc, '_run', fake_run)
    estado = rc.publication_state(raiz, 'abc1234')
    assert estado['state'] == 'PASS'
    assert 'pré-existente' in estado['reason']


def test_publication_fails_if_released_this_session(monkeypatch, raiz):
    def fake_run(comando, cwd):
        if comando[0] == 'gh':
            return 0, json.dumps([{'tagName': 'v1.0.0', 'publishedAt': '2026-12-01T10:00:00Z'}])
        if 'rev-parse' in comando:
            return 0, 'abc1234\n'
        return 0, ''

    monkeypatch.setattr(rc, '_run', fake_run)
    estado = rc.publication_state(raiz, 'abc1234')
    assert estado['state'] == 'FAIL'
    assert 'movida' in estado['reason']


def test_report_never_says_ready(monkeypatch, raiz):
    monkeypatch.setattr(rc, 'git_state', lambda r: {'branch': 'feat/agent-orchestration',
                                                    'head': 'abc1234', 'dirty': False,
                                                    'tags_at_head': []})
    monkeypatch.setattr(rc, 'artifacts', lambda r: {'ok': True, 'files': {'a': {}},
                                                    'sums_file': '', 'missing': []})
    monkeypatch.setattr(rc, 'sbom', lambda r: {'ok': True, 'components': 1})
    monkeypatch.setattr(rc, 'docs_cite_head', lambda r, h: {'ok': True, 'missing': []})
    monkeypatch.setattr(rc, 'ci_status', lambda r, h, *_: {'state': 'PASS', 'conclusion': 'success'})
    monkeypatch.setattr(rc, 'publication_state',
                        lambda r, h: {'state': 'PASS', 'reason': 'nada publicado'})

    payload = rc.build(raiz)
    assert payload['ready_to_publish'] is False
    assert payload['counts']['NOT_RUN'] >= 1
    assert payload['counts']['BLOCKED_BY_EXTERNAL'] >= 2
    assert any(item['id'] == 'release_authorization' for item in payload['items'])
    linhas = rc.as_lines(payload)
    assert any('pronto para publicar: não' in linha for linha in linhas)


def test_ci_mode_only_checks_what_the_runner_can_prove(monkeypatch, raiz):
    monkeypatch.setattr(rc, 'git_state', lambda r: {'branch': 'feat/agent-orchestration',
                                                    'head': 'abc1234', 'dirty': False,
                                                    'tags_at_head': []})
    monkeypatch.setattr(rc, 'docs_cite_head', lambda r, h: {'ok': True, 'missing': []})
    monkeypatch.setattr(rc, 'artifacts',
                        lambda r: (_ for _ in ()).throw(AssertionError('não deve rodar no CI')))
    monkeypatch.setattr(rc, 'sbom',
                        lambda r: (_ for _ in ()).throw(AssertionError('não deve rodar no CI')))

    payload = rc.build(raiz, ci_mode=True)
    ids = [item['id'] for item in payload['items']]
    assert 'artifacts_hashes' not in ids
    assert 'sbom' not in ids
    assert 'ci_green' not in ids
    assert 'docs_cite_head' in ids
    assert payload['ci_mode'] is True


def test_ci_mode_fails_on_documentation_drift(monkeypatch, raiz):
    monkeypatch.setattr(rc, 'git_state', lambda r: {'branch': 'feat/agent-orchestration',
                                                    'head': 'abc1234', 'dirty': False,
                                                    'tags_at_head': ['v9']})
    monkeypatch.setattr(rc, 'docs_cite_head',
                        lambda r, h: {'ok': False, 'missing': [{'file': 'x', 'reason': 'y'}]})
    payload = rc.build(raiz, ci_mode=True)
    falhas = {item['id'] for item in payload['items'] if item['state'] == 'FAIL'}
    assert falhas == {'docs_cite_head', 'no_tag_at_head'}
    assert rc.main(['--ci']) == 1      # deriva de doc tem de REPROVAR, não '0 ou 1'


def _wheel(tmp_path, com_modulos=True, com_crypto=True, com_entry=True):
    import zipfile

    pasta = tmp_path / 'release' / 'packages'
    pasta.mkdir(parents=True)
    wheel = pasta / 'dz23aibridge-1.0.0-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'w') as pacote:
        if com_modulos:
            for modulo in rc.MODULOS_OBRIGATORIOS:
                pacote.writestr(modulo, '# modulo')
        meta = 'Metadata-Version: 2.1\nName: dz23aibridge\n'
        if com_crypto:
            meta += 'Requires-Dist: cryptography>=42\n'
        pacote.writestr('dz23aibridge-1.0.0.dist-info/METADATA', meta)
        if com_entry:
            pacote.writestr('dz23aibridge-1.0.0.dist-info/entry_points.txt', '[console_scripts]\n')
    return wheel


def test_wheel_contents_ok(tmp_path):
    _wheel(tmp_path)
    resultado = rc.wheel_contents(tmp_path)
    assert resultado['ok'] is True
    assert resultado['missing_modules'] == []
    assert resultado['requires_cryptography'] is True
    assert resultado['entry_points'] is True


def test_wheel_contents_flags_missing_module(tmp_path):
    wheel = _wheel(tmp_path, com_modulos=False)
    import zipfile
    with zipfile.ZipFile(wheel, 'a') as pacote:      # só um módulo qualquer
        pacote.writestr('ai_bridge/proxy_auth.py', '# x')
    resultado = rc.wheel_contents(tmp_path)
    assert resultado['ok'] is False
    assert 'ai_bridge/fs_security.py' in resultado['missing_modules']


def test_wheel_contents_flags_missing_dependency(tmp_path):
    _wheel(tmp_path, com_crypto=False)
    resultado = rc.wheel_contents(tmp_path)
    assert resultado['ok'] is False
    assert resultado['requires_cryptography'] is False


def test_wheel_contents_without_wheel(tmp_path):
    resultado = rc.wheel_contents(tmp_path)
    assert resultado['ok'] is False
    assert 'nenhum wheel' in resultado['reason']


def _portable(tmp_path, com_cli=True):
    import zipfile

    pasta = tmp_path / 'release'
    pasta.mkdir(parents=True, exist_ok=True)
    zip_path = pasta / 'ai-bridge-1.0.0-portable-win64.zip'
    with zipfile.ZipFile(zip_path, 'w') as pacote:
        if com_cli:
            pacote.writestr('ai-bridge-1.0.0-portable-win64/ai-bridge-cli.exe', b'MZ')
    return zip_path


def test_portable_smoke_runs_the_extracted_cli(tmp_path, monkeypatch):
    _portable(tmp_path)
    monkeypatch.setattr(rc.sys, 'platform', 'win32')
    respostas = {
        ('doctor', '--json'): (0, '{"version": "1.0.0", "secrets": {}, "desktop": {}}'),
        ('sessions', 'kinds', '--json'): (0, '{"kinds": [{"id": "native"}, {"id": "supervisor"},'
                                            ' {"id": "handoff"}, {"id": "rerun"}]}'),
        ('auth', 'status'): (0, 'cofre: /tmp/tokens.json'),
    }
    chamadas = []

    def runner(cli, args, env=None):
        chamadas.append(tuple(args))
        assert env and env['AI_BRIDGE_CONFIG'].endswith('config.json')
        assert 'tokens.json' in env['AI_BRIDGE_TOKENS_FILE']
        return respostas[tuple(args)]

    resultado = rc.portable_smoke(tmp_path, runner=runner)
    assert resultado['state'] == 'PASS'
    assert len(resultado['checks']) == 4
    assert resultado['failed'] == []
    assert ('doctor', '--json') in chamadas


def test_portable_smoke_fails_when_doctor_breaks(tmp_path, monkeypatch):
    _portable(tmp_path)
    monkeypatch.setattr(rc.sys, 'platform', 'win32')

    def runner(cli, args, env=None):
        return (1, 'erro qualquer')

    resultado = rc.portable_smoke(tmp_path, runner=runner)
    assert resultado['state'] == 'FAIL'
    assert 'doctor' in resultado['failed']


def test_portable_smoke_is_not_run_off_windows(tmp_path, monkeypatch):
    _portable(tmp_path)
    monkeypatch.setattr(rc.sys, 'platform', 'linux')
    resultado = rc.portable_smoke(tmp_path)
    assert resultado['state'] == 'NOT_RUN'
    assert 'Windows' in resultado['reason']


def test_portable_smoke_reports_missing_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(rc.sys, 'platform', 'win32')
    resultado = rc.portable_smoke(tmp_path)
    assert resultado['state'] == 'FAIL'
    assert 'ausente' in resultado['reason']


def test_portable_smoke_reports_missing_cli(tmp_path, monkeypatch):
    _portable(tmp_path, com_cli=False)
    monkeypatch.setattr(rc.sys, 'platform', 'win32')
    resultado = rc.portable_smoke(tmp_path)
    assert resultado['state'] == 'FAIL'
    assert 'cli ausente' in resultado['reason']


def test_run_tests_parses_counts(monkeypatch, tmp_path):
    (tmp_path / 'tests').mkdir()

    class Proc:
        returncode = 0
        stdout = '....................\n1234 passed, 2 skipped in 300.12s\n'
        stderr = ''

    monkeypatch.setattr(rc.subprocess, 'run', lambda *a, **k: Proc())
    resultado = rc.run_tests(tmp_path)
    assert resultado['ok'] is True
    assert resultado['passed'] == 1234
    assert resultado['skipped'] == 2
    assert resultado['failed'] == 0


def test_run_tests_detects_failure(monkeypatch, tmp_path):
    (tmp_path / 'tests').mkdir()

    class Proc:
        returncode = 1
        stdout = '2 failed, 1200 passed in 10s\n'
        stderr = ''

    monkeypatch.setattr(rc.subprocess, 'run', lambda *a, **k: Proc())
    resultado = rc.run_tests(tmp_path)
    assert resultado['ok'] is False
    assert resultado['failed'] == 2


def test_run_tests_without_folder(tmp_path):
    assert rc.run_tests(tmp_path)['ok'] is False


def test_pytest_item_only_runs_with_the_flag(monkeypatch, raiz):
    monkeypatch.setattr(rc, 'git_state', lambda r: {'branch': 'feat/agent-orchestration',
                                                    'head': 'abc1234', 'dirty': False,
                                                    'tags_at_head': []})
    monkeypatch.setattr(rc, 'docs_cite_head', lambda r, h: {'ok': True, 'missing': []})
    monkeypatch.setattr(rc, 'artifacts', lambda r: {'ok': True, 'files': {'a': {}},
                                                    'sums_file': '', 'missing': []})
    monkeypatch.setattr(rc, 'sbom', lambda r: {'ok': True, 'components': 1})
    monkeypatch.setattr(rc, 'wheel_contents', lambda r: {'ok': True, 'files': 1})
    monkeypatch.setattr(rc, 'portable_smoke', lambda r: {'state': 'PASS', 'checks': [1]})
    monkeypatch.setattr(rc, 'ci_status', lambda r, h, *_: {'state': 'PASS', 'conclusion': 'success'})
    monkeypatch.setattr(rc, 'publication_state',
                        lambda r, h: {'state': 'PASS', 'reason': 'nada'})
    chamadas = []
    monkeypatch.setattr(rc, 'run_tests', lambda r: chamadas.append(1) or {
        'ok': True, 'passed': 10, 'skipped': 1, 'failed': 0})

    sem_flag = {item['id']: item['state'] for item in rc.build(raiz)['items']}
    assert sem_flag['pytest_local'] == 'NOT_RUN'

    com_flag = {item['id']: item['state'] for item in rc.build(raiz, with_tests=True)['items']}
    assert com_flag['pytest_local'] == 'PASS'
    assert chamadas == [1]


def test_ci_status_ignores_runs_from_other_commits(monkeypatch, tmp_path):
    """CI verde de outro commit não pode aprovar o HEAD medido."""
    monkeypatch.setattr(rc.shutil, 'which', lambda nome: '/usr/bin/gh')
    monkeypatch.setattr(rc, '_run', lambda *a, **k: (0, json.dumps([
        {'headSha': 'aaaaaaaaaaaa', 'conclusion': 'success'}])))
    resultado = rc.ci_status(tmp_path, 'bbbbbbbbbbbb')
    assert resultado['state'] == 'NOT_RUN'
    assert 'bbbbbbb' in resultado['reason']


def test_ci_status_passes_only_for_the_same_commit(monkeypatch, tmp_path):
    monkeypatch.setattr(rc.shutil, 'which', lambda nome: '/usr/bin/gh')
    monkeypatch.setattr(rc, '_run', lambda *a, **k: (0, json.dumps([
        {'headSha': 'bbbbbbbbbbbb', 'conclusion': 'success'}])))
    assert rc.ci_status(tmp_path, 'bbbbbbbbbbbb')['state'] == 'PASS'


def test_ci_status_reports_running_head_as_not_run(monkeypatch, tmp_path):
    monkeypatch.setattr(rc.shutil, 'which', lambda nome: '/usr/bin/gh')
    monkeypatch.setattr(rc, '_run', lambda *a, **k: (0, json.dumps([
        {'headSha': 'bbbbbbbbbbbb', 'conclusion': ''}])))
    assert rc.ci_status(tmp_path, 'bbbbbbbbbbbb')['state'] == 'NOT_RUN'


def test_ready_to_publish_is_derived_from_the_items(monkeypatch, raiz):
    monkeypatch.setattr(rc, 'git_state', lambda r: {
        'branch': 'feat/agent-orchestration', 'head': 'abc1234', 'dirty': False,
        'tags_at_head': []})
    monkeypatch.setattr(rc, 'docs_cite_head', lambda r, h: {'ok': True, 'missing': []})
    monkeypatch.setattr(rc, 'artifacts', lambda r: {'ok': True, 'files': {}, 'missing': []})
    monkeypatch.setattr(rc, 'sbom', lambda r: {'ok': True, 'components': 1})
    monkeypatch.setattr(rc, 'wheel_contents', lambda r: {'ok': True, 'files': 1})
    monkeypatch.setattr(rc, 'portable_smoke', lambda r: {'state': 'PASS', 'checks': [1]})
    monkeypatch.setattr(rc, 'ci_status', lambda r, h, *_: {'state': 'PASS', 'conclusion': 'success'})
    monkeypatch.setattr(rc, 'publication_state', lambda r, h: {'state': 'PASS', 'reason': ''})

    payload = rc.build(raiz)
    # os itens fixos (janela nativa, instalador, etc.) continuam impedindo publicação
    assert payload['ready_to_publish'] is False
    assert 'native_window' in payload['reason'] or 'BLOCKED' in payload['reason']
    assert payload['ok'] is True             # ok reflete FAIL, não NOT_RUN


def test_release_check_includes_architecture_gate(monkeypatch, raiz):
    monkeypatch.setattr(rc, 'git_state', lambda r: {
        'branch': 'feat/architecture', 'head': 'abc1234', 'dirty': False,
        'tags_at_head': []})
    monkeypatch.setattr(rc, 'docs_cite_head', lambda r, h: {'ok': True, 'missing': []})
    monkeypatch.setattr(rc, 'architecture_hygiene',
                        lambda r: {'state': 'PASS', 'detail': '51 módulos, 111 arestas'})
    payload = rc.build(raiz, ci_mode=True)
    item = next(item for item in payload['items'] if item['id'] == 'architecture_hygiene')
    assert item['state'] == 'PASS'
    assert '51 módulos' in item['detail']


def test_architecture_gate_is_not_run_for_an_incomplete_checkout(tmp_path):
    resultado = rc.architecture_hygiene(tmp_path)
    assert resultado['state'] == 'NOT_RUN'


def test_ci_status_matches_short_head_against_branch_listing(monkeypatch, tmp_path):
    """`gh --commit` exige SHA completo em algumas versões: o filtro é nosso."""
    monkeypatch.setattr(rc.shutil, 'which', lambda nome: '/usr/bin/gh')
    saida = json.dumps([
        {'headSha': 'ffffffffffff', 'conclusion': 'success'},
        {'headSha': 'abcdef123456', 'conclusion': 'success'},
    ])
    monkeypatch.setattr(rc, '_run', lambda *a, **k: (0, saida))
    assert rc.ci_status(tmp_path, 'abcdef1')['state'] == 'PASS'
    assert rc.ci_status(tmp_path, 'abcdef1')['sha'] == 'abcdef1'


def test_ci_status_uses_the_current_dedicated_branch(monkeypatch, tmp_path):
    monkeypatch.setattr(rc.shutil, 'which', lambda nome: '/usr/bin/gh')
    chamadas = []

    def fake_run(args, root):
        chamadas.append(args)
        return 0, json.dumps([{'headSha': 'abcdef123456', 'conclusion': 'success'}])

    monkeypatch.setattr(rc, '_run', fake_run)
    assert rc.ci_status(tmp_path, 'abcdef1', 'codex/professional-v2')['state'] == 'PASS'
    assert '--branch' in chamadas[0]
    assert chamadas[0][chamadas[0].index('--branch') + 1] == 'codex/professional-v2'


def test_publication_report_separates_draft_from_published(monkeypatch, tmp_path):
    """Rascunho não é publicação, mas também não é release pré-existente do dono."""
    monkeypatch.setattr(rc.shutil, 'which', lambda nome: '/usr/bin/gh')
    monkeypatch.setattr(rc, '_run', lambda *a, **k: (0, json.dumps([
        {'tagName': 'v1.0.0-rc.1', 'name': 'candidato', 'isDraft': True,
         'publishedAt': '0001-01-01T00:00:00Z'},
        {'tagName': 'latest', 'name': 'antigo', 'isDraft': False,
         'publishedAt': '2026-10-28T10:32:50Z'},
    ])))
    resultado = rc.publication_state(tmp_path, 'abcdef1')
    assert resultado['state'] == 'PASS'
    assert 'rascunho' in resultado['reason']
    assert 'v1.0.0-rc.1' in resultado['reason']
    assert 'publicado nesta sessão' not in resultado['reason']
