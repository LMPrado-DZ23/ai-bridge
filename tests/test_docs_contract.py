"""Contrato de documentação: arquivos exigidos existem e não mentem.

Documentação é parte do aceite (G8). Este teste evita que os arquivos
obrigatórios desapareçam ou fiquem desatualizados em relação ao pacote.
"""
import re

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED = ('README.md', 'README.en.md', 'SECURITY.md', 'CONTRIBUTING.md',
            'CHANGELOG.md', 'LICENSE', 'pyproject.toml')


def test_required_documents_exist():
    for name in REQUIRED:
        path = ROOT / name
        assert path.is_file(), f'falta {name}'
        assert path.stat().st_size > 200, f'{name} parece vazio'


def test_pyproject_points_at_existing_readme_and_license():
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    assert (ROOT / project['readme']).is_file()
    # PEP 639: licença como expressão SPDX, não tabela
    assert project['license'] == 'MIT'
    assert 'LICENSE' in project['license-files']
    assert 'MIT License' in (ROOT / 'LICENSE').read_text(encoding='utf-8')


def test_changelog_has_unreleased_section():
    text = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
    assert '## [Unreleased]' in text
    assert '### Corrigido' in text and '### Adicionado' in text


def test_security_policy_documents_the_report_channel():
    text = (ROOT / 'SECURITY.md').read_text(encoding='utf-8')
    assert 'security/advisories/new' in text
    assert 'keyring' in text


def test_english_readme_links_the_portuguese_one():
    text = (ROOT / 'README.en.md').read_text(encoding='utf-8')
    assert 'README.md' in text
    assert 'Trusted Publishing' in text


def test_engineering_docs_exist():
    docs = ROOT / 'docs' / 'engineering'
    for name in ('BASELINE', 'ARCHITECTURE', 'SECURITY_AUDIT',
                 'COMPATIBILITY_MATRIX', 'ROADMAP', 'PROGRESS', 'TROUBLESHOOTING'):
        assert (docs / f'{name}.md').is_file(), f'falta docs/engineering/{name}.md'


def test_v4_conformance_matrix_exists_and_is_honest():
    """O V4 exige classificar cada gate com evidência, sem inventar aprovação."""
    path = ROOT / 'docs' / 'engineering' / 'V4-CONFORMANCE.md'
    assert path.is_file()
    text = path.read_text(encoding='utf-8')
    for gate in ('G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'G7', 'G8', 'G9', 'G10'):
        assert f'**{gate}' in text, gate
    assert 'BLOCKED_BY_EXTERNAL' in text
    assert 'NOT_RUN' in text
    # não pode declarar pronto o que não foi executado
    assert 'production-ready' in text.lower()


def test_release_runbook_is_reproducible():
    path = ROOT / 'docs' / 'RELEASE.md'
    assert path.is_file()
    text = path.read_text(encoding='utf-8')
    for token in ('-m build', '-m twine check', 'git tag -a v1.0.0',
                  'Trusted Publisher', 'Rollback'):
        assert token in text, token
    assert 'irreversível' in text


def test_architecture_documents_the_execution_path():
    """O documento já ficou desatualizado uma vez (execução 'sempre false')."""
    text = (ROOT / 'docs' / 'engineering' / 'ARCHITECTURE.md').read_text(encoding='utf-8')
    for module in ('runtime.py', 'supervisor.py', 'execution_policy.py',
                   'process_runner.py', 'agent_jobs.py', 'adapters/'):
        assert module in text, module
    assert 'Tela Tarefas (UX1)' in text
    assert 'sempre false' not in text          # a constante virou política


def test_readme_en_covers_cli_mcp_and_the_execution_gate():
    text = (ROOT / 'README.en.md').read_text(encoding='utf-8')
    for token in ('ai-bridge doctor', 'mcp serve', 'ai_bridge.policy/v1',
                  'Execution is opt-in', 'jobs prune'):
        assert token in text, token


def test_routing_gap_is_documented_not_hidden():
    """`routing.py` não é importado: a dívida precisa estar escrita."""
    roadmap = (ROOT / 'docs' / 'engineering' / 'ROADMAP.md').read_text(encoding='utf-8')
    conform = (ROOT / 'docs' / 'engineering' / 'V4-CONFORMANCE.md').read_text(encoding='utf-8')
    assert 'routing.py' in roadmap and 'não' in roadmap
    assert 'fallback' in conform.lower()


def test_troubleshooting_covers_measured_environment_failures():
    """Cada item aqui custou tempo real nesta sessão; não podem sumir."""
    text = (ROOT / 'docs' / 'engineering' / 'TROUBLESHOOTING.md').read_text(encoding='utf-8')
    assert 'Could not create temporary directory' in text      # binário one-file
    assert 'icacls' in text                                     # ACL de ~/.codex
    assert 'ai-bridge-cli.exe' in text                          # CLI via instalador


def test_changelog_states_that_nothing_was_published_yet():
    """O rótulo [1.0.0] é histórico; a primeira publicação sai do Unreleased."""
    text = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
    assert 'Nada foi publicado no PyPI ainda' in text
    assert '404' in text
    assert 'base herdada' in text


def test_release_candidate_documents_artifacts_and_honest_os_matrix():
    """RC não pode declarar homologado um SO que não foi executado."""
    text = (ROOT / 'docs' / 'RELEASE_CANDIDATE.md').read_text(encoding='utf-8')
    assert 'nada foi publicado' in text.lower()
    assert 'Windows 11 x64' in text and 'VALIDADO' in text
    assert 'Linux | wheel/sdist | **PARCIAL**' in text
    assert 'macOS | wheel/sdist | **PARCIAL**' in text
    assert 'makensis' in text


def test_release_candidate_script_is_reproducible():
    script = (ROOT / 'scripts' / 'build_release_candidate.py').read_text(encoding='utf-8')
    assert 'SHA256SUMS.txt' in script
    assert 'sbom.cdx.json' in script
    assert 'portable' in script
    assert 'build' in script and '--no-isolation' in script


def test_readme_does_not_promise_cli_from_the_gui_binary():
    """Medido: binário de janela não tem stdout; a CLI tem binário próprio."""
    text = (ROOT / 'README.md').read_text(encoding='utf-8')
    assert 'ai-bridge-cli.exe' in text
    assert 'O mesmo binário abre o desktop' not in text
    assert 'exit -1' in text          # a medição que motivou a separação


def test_readme_states_what_is_published_versus_branch():
    """README é o estado real: precisa separar publicado de não publicado."""
    text = (ROOT / 'README.md').read_text(encoding='utf-8')
    assert 'Estado desta versão' in text
    assert '2026-11-06' in text            # build do release latest
    assert 'não publicado' in text
    assert '404' in text                   # PyPI
    assert 'snapshot de 2026-11-30' in text


def test_readme_mentions_the_cycle_c_surface():
    text = (ROOT / 'README.md').read_text(encoding='utf-8')
    for term in ('Revisões', 'Workflows', 'handoff', 'consensus', 'workspaces'):
        assert term in text, term


def test_readme_images_exist_and_are_current():
    """Imagem quebrada ou de outra época no README é promessa falsa."""
    text = (ROOT / 'README.md').read_text(encoding='utf-8')
    referenced = set(re.findall(r'src="(docs/[^"]+\.png)"', text))
    for esperada in ('01-home-destinos', '02-agentes', '03-tarefas-politica',
                     '04-monitoramento', '05-provedores-diagnostico'):
        assert f'docs/images/{esperada}.png' in referenced, esperada
    for rel in referenced:
        path = ROOT / rel
        assert path.is_file(), rel
        assert path.stat().st_size > 20_000, f'{rel} parece vazia'
        assert path.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n', rel


def test_readme_documents_the_session_and_diagnostics_features():
    """README precisa citar o que a UI entrega; recurso sem doc é recurso invisível."""
    text = (ROOT / 'README.md').read_text(encoding='utf-8')
    for term in ('login que já existe', 'providers check', 'config export',
                 'credencial', 'URL exata'):
        assert term in text, term


def test_english_readme_mentions_the_same_shortcut():
    text = (ROOT / 'README.en.md').read_text(encoding='utf-8')
    assert 'existing login' in text
    assert 'providers check' in text


def test_readme_to_pdf_converter_handles_the_real_readme(tmp_path, monkeypatch):
    """O conversor precisa dar conta do README real: tabelas, imagens e links."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        'readme_to_pdf', ROOT / 'scripts' / 'readme_to_pdf.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    html_out = module.convert((ROOT / 'README.md').read_text(encoding='utf-8'))
    assert '<table>' in html_out
    assert html_out.count('<img ') >= 5
    assert '\x00' not in html_out
    assert '<h1>' in html_out and '<h2>' in html_out
    assert '<pre><code>' in html_out
    # tabela crua não pode sobreviver
    assert not any(line.startswith('|') for line in html_out.splitlines())


def test_pdf_exists_and_is_a_pdf():
    """O PDF entregue ao revisor tem de ser um PDF de verdade, com as imagens."""
    pdf = ROOT / 'docs' / 'AI-Bridge-README-2026-12-01.pdf'
    assert pdf.is_file()
    data = pdf.read_bytes()
    assert data[:5] == b'%PDF-'
    assert data.count(b'/Subtype /Image') + data.count(b'/Subtype/Image') >= 5
