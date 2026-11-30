"""Contrato do workflow de release.

Publicar é irreversível: o workflow precisa provar a suíte verde, o wheel
completo e a instalação antes de enviar ao PyPI. Estes testes travam isso.
"""
import re
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'release-please.yml'
DOCS = ROOT / 'docs' / 'RELEASE.md'


@pytest.fixture(scope='module')
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))


def _steps(workflow, job) -> list[dict]:
    return workflow['jobs'][job]['steps']


def _texts(workflow, job) -> str:
    return ' '.join(
        str(step.get('name', '')) + ' ' + str(step.get('run', ''))
        for step in _steps(workflow, job))


def test_workflow_filename_is_the_trusted_publisher_name():
    """O PyPI registra o publisher pelo nome do arquivo; renomear quebra tudo."""
    assert WORKFLOW.name == 'release-please.yml'


def test_publish_uses_the_registered_environment_and_oidc(workflow):
    publish = workflow['jobs']['publish']
    assert publish['environment']['name'] == 'pypi'
    assert publish['permissions']['id-token'] == 'write'
    assert publish['permissions']['contents'] == 'read'


def test_project_url_matches_the_package_name(workflow):
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    url = workflow['jobs']['publish']['environment']['url']
    assert url.endswith(f"/{project['name']}")


def test_release_runs_the_suite_before_building(workflow):
    """Taguear um commit quebrado não pode publicar: a suíte roda antes."""
    text = _texts(workflow, 'build')
    assert 'pytest tests/' in text
    assert text.index('pytest tests/') < text.index('-m build')


def test_release_checks_adapters_and_subpackages(workflow):
    """O mesmo ponto cego que deixou `ai_bridge.adapters` fora do wheel."""
    text = _texts(workflow, 'build')
    assert 'ai_bridge/adapters/execution.py' in text
    assert 'subpacotes no wheel' in text
    assert "if 'adapters' not in subpackages" in text


def test_release_installs_the_wheel_and_smoke_tests_it(workflow):
    text = _texts(workflow, 'build')
    assert 'python -m venv' in text
    assert 'pip install --quiet dist/*.whl' in text
    assert 'ai-bridge doctor --json' in text


def test_release_validates_metadata(workflow):
    assert '-m twine check' in _texts(workflow, 'build')


def test_all_actions_are_pinned_by_commit_sha(workflow):
    for job in ('build', 'publish'):
        for step in _steps(workflow, job):
            uses = step.get('uses')
            if not uses:
                continue
            assert re.search(r'@[0-9a-f]{40}$', uses), f'action sem SHA fixo: {uses}'


def test_triggers_are_tags_and_manual_only(workflow):
    triggers = workflow.get('on') or workflow.get(True)
    assert 'push' in triggers and 'tags' in triggers['push']
    assert 'workflow_dispatch' in triggers


def test_documentation_matches_the_workflow(workflow):
    text = DOCS.read_text(encoding='utf-8')
    assert 'release-please.yml' in text
    assert workflow['jobs']['publish']['environment']['name'] in text
    assert 'Trusted Publisher' in text
