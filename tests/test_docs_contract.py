"""Contrato de documentação: arquivos exigidos existem e não mentem.

Documentação é parte do aceite (G8). Este teste evita que os arquivos
obrigatórios desapareçam ou fiquem desatualizados em relação ao pacote.
"""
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
    assert project['license']['text'] == 'MIT'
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
