"""Contrato de empacotamento (PyPI/Trusted Publishing).

O `python -m build` do CI valida o artefato; estes testes garantem que os
metadados não regridam silenciosamente entre commits.
"""
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = ROOT / 'pyproject.toml'


def _project() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding='utf-8'))['project']


def test_distribution_name_is_registered_on_pypi():
    """O nome precisa ser o mesmo do Trusted Publisher no PyPI."""
    assert _project()['name'] == 'dz23aibridge'


def test_version_is_sourced_from_the_app_version():
    from ai_bridge.version import APP_VERSION

    project = _project()
    assert project['dynamic'] == ['version']
    attr = tomllib.loads(PYPROJECT.read_text(encoding='utf-8'))['tool']['setuptools']['dynamic']['version']['attr']
    assert attr == 'ai_bridge.version.APP_VERSION'
    assert APP_VERSION.count('.') >= 1


def test_console_script_dispatches_cli_and_desktop():
    """O mesmo binário abre o desktop sem argumentos e roda a CLI com subcomando."""
    assert _project()['scripts']['ai-bridge'] == 'ai_bridge.cli:main'
    assert (ROOT / 'entry.py').is_file()
    assert (ROOT / 'ai_bridge' / 'cli.py').is_file()
    cli = (ROOT / 'ai_bridge' / 'cli.py').read_text(encoding='utf-8')
    assert 'from entry import main as desktop_main' in cli


def _dependency_name(spec: str) -> str:
    """'tomli>=2.0; python_version < "3.11"' -> 'tomli'."""
    return spec.split(';')[0].split('>')[0].split('=')[0].split('<')[0].strip().lower()


def test_runtime_dependencies_match_requirements():
    """pyproject e requirements.txt não podem divergir (exceto build-only)."""
    declared = {_dependency_name(dep) for dep in _project()['dependencies']}
    requirements = set()
    for line in (ROOT / 'requirements.txt').read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        requirements.add(_dependency_name(line))
    build_only = {'pyinstaller'}
    assert requirements - build_only == declared


def test_ui_assets_are_declared_as_package_data():
    config = tomllib.loads(PYPROJECT.read_text(encoding='utf-8'))
    package_data = config['tool']['setuptools']['package-data']['ai_bridge']
    joined = ' '.join(package_data)
    for needed in ('ui/*.html', 'ui/*.js', 'ui/*.css', 'ui/assets'):
        assert needed in joined, f'package-data sem {needed}'


def test_publish_workflow_matches_the_registered_publisher():
    """O PyPI registra o publisher pelo nome do arquivo do workflow."""
    workflow = (ROOT / '.github' / 'workflows' / 'release-please.yml')
    assert workflow.is_file(), 'workflow registrado no PyPI precisa existir'
    text = workflow.read_text(encoding='utf-8')
    assert 'environment:' in text and 'pypi' in text
    assert 'id-token: write' in text
    assert 'pypa/gh-action-pypi-publish' in text
    # Nenhum token literal no repositório.
    assert 'pypi-AgEI' not in text
    assert 'password:' not in text
