"""Workspaces autorizados (F6): validação, cadastro e estado git somente leitura."""
import json
import stat
import subprocess
import sys

import pytest

from ai_bridge import workspaces


def _make_dir_link(link, target) -> bool:
    """Cria um link de diretório: symlink ou, no Windows sem privilégio, junction."""
    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if sys.platform == 'win32':
        completed = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)],
                                   capture_output=True, text=True)
        return completed.returncode == 0
    return False


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=t@t',
                    '-c', 'user.name=t', *args], check=True,
                   capture_output=True)


@pytest.fixture
def store(tmp_path, monkeypatch):
    file = tmp_path / 'workspaces.json'
    monkeypatch.setattr(workspaces, 'store_path', lambda root=None: file)
    return file


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    (root / 'a.py').write_text('x = 1\n', encoding='utf-8')
    _git(root, 'add', 'a.py')
    _git(root, 'commit', '-q', '-m', 'base')
    return root


# ─── validação de caminho ─────────────────────────────────────────────────

def test_missing_path_is_refused(tmp_path):
    with pytest.raises(workspaces.WorkspaceError, match='não existe'):
        workspaces.normalize_path(tmp_path / 'nada')


def test_file_is_refused(tmp_path):
    target = tmp_path / 'arquivo.txt'
    target.write_text('x', encoding='utf-8')
    with pytest.raises(workspaces.WorkspaceError, match='diretório'):
        workspaces.normalize_path(target)


def test_empty_path_is_refused():
    with pytest.raises(workspaces.WorkspaceError, match='informe'):
        workspaces.normalize_path('   ')


def test_path_is_resolved(repo):
    assert workspaces.normalize_path(str(repo)) == repo.resolve()


def test_quoted_path_is_accepted(repo):
    assert workspaces.normalize_path(f'"{repo}"') == repo.resolve()


def test_symlink_is_stored_resolved(repo, tmp_path):
    link = tmp_path / 'link'
    if not _make_dir_link(link, repo):
        pytest.skip('sem privilégio para symlink/junction neste sistema')
    assert workspaces.normalize_path(link) == repo.resolve()


# ─── estado git ───────────────────────────────────────────────────────────

def test_git_state_reports_branch_and_clean(repo):
    state = workspaces.git_state(repo)
    assert state['git'] is True
    assert state['branch']
    assert state['dirty'] is False
    assert state['changed_files'] == 0


def test_git_state_reports_dirty_changes(repo):
    (repo / 'a.py').write_text('x = 2\n', encoding='utf-8')
    state = workspaces.git_state(repo)
    assert state['dirty'] is True
    assert state['changed_files'] == 1


def test_directory_outside_any_repo_is_not_git(tmp_path, monkeypatch):
    monkeypatch.setattr(workspaces, '_git', lambda *a, **k: '')
    plain = tmp_path / 'sem-git'
    plain.mkdir()
    assert workspaces.git_state(plain)['git'] is False


def test_subdirectory_inside_a_repo_is_flagged_as_not_the_root(repo):
    """Uma subpasta responde `git: True`, mas não é raiz de projeto."""
    nested = repo / 'sub'
    nested.mkdir()
    state = workspaces.git_state(nested)
    assert state['git'] is True
    assert state['is_repo_root'] is False
    assert state['repo_root']


def test_repo_root_is_reported_for_the_project_itself(repo):
    state = workspaces.git_state(repo)
    assert state['is_repo_root'] is True
    assert state['repo_root'].endswith('repo')


# ─── cadastro ─────────────────────────────────────────────────────────────

def test_add_and_list(store, repo):
    added = workspaces.add(repo)
    assert added['exists'] is True
    assert added['git'] is True
    listing = workspaces.listing()
    assert [item['path'] for item in listing] == [str(repo.resolve())]


def test_duplicate_is_refused(store, repo):
    workspaces.add(repo)
    with pytest.raises(workspaces.WorkspaceError, match='já cadastrado'):
        workspaces.add(repo)


def test_duplicate_via_symlink_is_refused(store, repo, tmp_path):
    workspaces.add(repo)
    link = tmp_path / 'atalho'
    if not _make_dir_link(link, repo):
        pytest.skip('sem privilégio para symlink/junction neste sistema')
    with pytest.raises(workspaces.WorkspaceError, match='já cadastrado'):
        workspaces.add(link)


def test_limit_is_enforced(store, tmp_path, monkeypatch):
    monkeypatch.setattr(workspaces, 'MAX_WORKSPACES', 2)
    for index in range(2):
        folder = tmp_path / f'w{index}'
        folder.mkdir()
        workspaces.add(folder)
    third = tmp_path / 'w2'
    third.mkdir()
    with pytest.raises(workspaces.WorkspaceError, match='limite'):
        workspaces.add(third)


def test_label_defaults_to_the_folder_name(store, repo):
    assert workspaces.add(repo)['label'] == repo.name


def test_custom_label_is_kept(store, repo):
    assert workspaces.add(repo, label='Projeto X')['label'] == 'Projeto X'


def test_remove(store, repo):
    workspaces.add(repo)
    assert workspaces.remove(repo) is True
    assert workspaces.listing() == []


def test_remove_unknown_is_refused(store, repo):
    with pytest.raises(workspaces.WorkspaceError, match='não cadastrado'):
        workspaces.remove(repo)


def test_missing_directory_is_marked_not_dropped(store, tmp_path):
    folder = tmp_path / 'some'
    folder.mkdir()
    workspaces.add(folder)
    folder.rmdir()
    listing = workspaces.listing()
    assert listing[0]['exists'] is False
    assert listing[0]['path'].endswith('some')


def test_prune_removes_vanished_entries(store, tmp_path, repo):
    gone = tmp_path / 'vai-sumir'
    gone.mkdir()
    workspaces.add(gone)
    workspaces.add(repo)
    gone.rmdir()
    assert workspaces.prune() == 1
    assert [item['path'] for item in workspaces.listing()] == [str(repo.resolve())]


def test_paths_lists_only_existing(store, tmp_path, repo):
    gone = tmp_path / 'x'
    gone.mkdir()
    workspaces.add(gone)
    workspaces.add(repo)
    gone.rmdir()
    assert workspaces.paths() == [str(repo.resolve())]


# ─── arquivo do cadastro ──────────────────────────────────────────────────

def test_file_is_private_and_valid_json(store, repo):
    workspaces.add(repo)
    payload = json.loads(store.read_text(encoding='utf-8'))
    assert payload['schema'] == workspaces.SCHEMA
    assert len(payload['workspaces']) == 1
    if sys.platform != 'win32':
        assert stat.S_IMODE(store.stat().st_mode) == 0o600


def test_corrupt_file_degrades_to_empty(store):
    store.write_text('{nao é json', encoding='utf-8')
    assert workspaces.listing() == []


def test_wrong_shape_degrades_to_empty(store):
    store.write_text('{"workspaces": "nada"}', encoding='utf-8')
    assert workspaces.listing() == []


def test_entries_without_path_are_ignored(store):
    store.write_text('{"workspaces": [{"label": "sem path"}]}', encoding='utf-8')
    assert workspaces.listing() == []


def test_store_directory_is_private(store, repo):
    """O arquivo é 0600; o diretório também não deve ser legível por outros."""
    workspaces.add(repo)
    if sys.platform == 'win32':
        pytest.skip('permissão POSIX não se aplica no Windows')
    assert stat.S_IMODE(store.parent.stat().st_mode) == 0o700
