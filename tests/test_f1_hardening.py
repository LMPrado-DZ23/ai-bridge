"""F1 hardening tests: credential preflight, runner limits and job lifecycle.

These tests exercise real processes and real SQLite files in ``tmp_path``; they
never touch the user's config, keyring or credentials.
"""
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ai_bridge import agent_jobs, agents, oauth
from ai_bridge import config as cfg
from ai_bridge.bridge import Bridge


# ─── F1/A1 — preflight must accept OAuth and env_key credentials ─────────────

def _add_provider(name, *, auth=None, env_key=None, base_url='', protocol='chat'):
    cfg.add_provider(name, base_url, '', [{'id': 'm1', 'label': 'M1'}],
                     auth=auth, protocol=protocol, env_key=env_key)
    cfg.set_active_model(f'{name}/m1')


@pytest.fixture
def no_codex_session(monkeypatch, tmp_path):
    """Point the Codex OAuth source at an empty home so status is deterministic."""
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'codex-home'))
    oauth._CACHE.clear()
    yield
    oauth._CACHE.clear()


def test_preflight_accepts_oauth_provider(monkeypatch, no_codex_session):
    _add_provider('Codex (OAuth)', auth={'kind': 'oauth', 'source': 'codex'},
                  protocol='responses')
    monkeypatch.setattr(oauth, 'status',
                        lambda provider: {'kind': 'oauth', 'source': 'codex',
                                          'connected': True})
    monkeypatch.setattr(Bridge, 'test_provider',
                        lambda self, *a, **k: {'ok': True})
    assert Bridge()._preflight_active_provider() == {'ok': True}


def test_preflight_reports_missing_oauth_session_without_lying(monkeypatch, no_codex_session):
    _add_provider('Codex (OAuth)', auth={'kind': 'oauth', 'source': 'codex'},
                  protocol='responses')
    result = Bridge()._preflight_active_provider()
    assert result['ok'] is False
    assert 'credencial utilizável' in result['error']
    assert 'chave API' not in result['error']


def test_preflight_accepts_environment_key_provider(monkeypatch):
    monkeypatch.setenv('AB_TEST_ENV_KEY', 'sk-from-environment')
    _add_provider('Env Provider', env_key='AB_TEST_ENV_KEY',
                  base_url='https://api.example.test/v1')
    monkeypatch.setattr(Bridge, 'test_provider', lambda self, *a, **k: {'ok': True})
    assert Bridge()._preflight_active_provider() == {'ok': True}


def test_preflight_rejects_provider_without_any_credential(monkeypatch):
    monkeypatch.delenv('AB_TEST_MISSING_KEY', raising=False)
    _add_provider('No Cred', env_key='AB_TEST_MISSING_KEY',
                  base_url='https://api.example.test/v1')
    result = Bridge()._preflight_active_provider()
    assert result['ok'] is False
    assert 'credencial utilizável' in result['error']


def test_test_provider_uses_environment_key_instead_of_failing(monkeypatch):
    monkeypatch.setenv('AB_TEST_ENV_KEY', 'sk-from-environment')
    _add_provider('Env Provider', env_key='AB_TEST_ENV_KEY',
                  base_url='https://api.example.test/v1')
    seen = {}

    class FakeResponse:
        status_code = 200
        text = ''

        @staticmethod
        def json():
            return {'data': [{'id': 'm1'}]}

    def fake_get(url, headers=None, timeout=None, **kwargs):
        seen['headers'] = headers or {}
        return FakeResponse()

    monkeypatch.setattr('ai_bridge.bridge.httpx.get', fake_get)
    result = Bridge().test_provider('', '', 'Env Provider')
    assert result['ok'] is True
    assert seen['headers'].get('Authorization') == 'Bearer sk-from-environment'


# ─── F1/S1,S2 — bounded output and real process-tree termination ─────────────

def test_truncate_reports_truncation():
    text, truncated = agents._truncate('x' * 50, 10)
    assert text == 'x' * 10
    assert truncated is True
    assert agents._truncate('short', 10) == ('short', False)
    assert agents._truncate(None, 10) == ('', False)


def test_allowlist_ignores_roots_that_do_not_exist(tmp_path):
    inside = tmp_path / 'repo'
    inside.mkdir()
    missing = tmp_path / 'does-not-exist'
    assert agents._within_allowlist(inside.resolve(), [str(missing)]) is False
    assert agents._within_allowlist(inside.resolve(), [str(missing), str(tmp_path)]) is True


def test_within_allowlist_and_unc_rejection(tmp_path):
    inside = tmp_path / 'repo'
    inside.mkdir()
    other = tmp_path / 'other'
    other.mkdir()

    assert agents._within_allowlist(inside.resolve(), None) is True
    assert agents._within_allowlist(inside.resolve(), [str(tmp_path)]) is True
    assert agents._within_allowlist(other.resolve(), [str(inside)]) is False
    assert agents._is_unc(Path(r'\\server\share\repo')) is True
    assert agents._is_unc(Path(r'C:\work\repo')) is False


def test_delegate_refuses_workspace_outside_allowlist(tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    repo.mkdir()
    allowed = tmp_path / 'allowed'
    allowed.mkdir()
    # A native executable is required, otherwise the wrapper/executable check
    # fires before the workspace policy is evaluated.
    original_which = shutil.which
    monkeypatch.setattr(agents.shutil, 'which',
                        lambda name: sys.executable if name == 'codex' else original_which(name))
    with pytest.raises(PermissionError):
        agents.delegate('codex', 'review', str(repo), consent=True,
                        allowed_roots=[str(allowed)])


def test_terminate_tree_kills_a_real_process_and_confirms():
    process = subprocess.Popen(
        [sys.executable, '-c', 'import time; time.sleep(30)'],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=(sys.platform != 'win32'),
    )
    started = time.time()
    assert agents._terminate_tree(process) == 'confirmed'
    assert time.time() - started < 20
    assert process.poll() is not None   # really dead, not merely asked to die


@pytest.mark.skipif(shutil.which('git') is None, reason='git required')
def test_delegate_timeout_truncates_output_and_confirms_termination(tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    (repo / 'file.txt').write_text('x', encoding='utf-8')
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t',
                    'add', 'file.txt'], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t',
                    'commit', '-qm', 'seed'], check=True)

    # Make the runner call this interpreter instead of a real agent CLI.
    script = 'import time; print("A" * 1000, flush=True); time.sleep(30)'
    monkeypatch.setitem(agents.COMMANDS, 'codex', ('codex', '-c', script))
    original_which = shutil.which
    monkeypatch.setattr(agents.shutil, 'which',
                        lambda name: sys.executable if name == 'codex' else original_which(name))

    result = agents.delegate('codex', 'do work', str(repo), consent=True,
                             timeout=2, max_output_bytes=100,
                             allowed_roots=[str(tmp_path)])
    try:
        assert result['status'] == 'timeout'
        assert len(result['output']) <= 100
        assert result['terminated'] == 'confirmed'
    finally:
        shutil.rmtree(Path(result['worktree']).parent, ignore_errors=True)


# ─── F1/S7-S10 — durable job lifecycle ──────────────────────────────────────

def test_job_cancellation_requires_confirmation(tmp_path):
    store = agent_jobs.JobStore(tmp_path / 'jobs.db')
    job = store.create('codex')
    assert store.transition(job, 'queued', 'running')
    assert store.cancel(job) == 'cancel_requested'
    assert store.get(job)['state'] == 'cancel_requested'
    assert store.confirm_cancelled(job) is True
    assert store.get(job)['state'] == 'cancelled'
    with pytest.raises(ValueError):
        store.transition(job, 'cancelled', 'running')


def test_cancel_of_queued_job_is_immediate(tmp_path):
    store = agent_jobs.JobStore(tmp_path / 'jobs.db')
    job = store.create('claude')
    assert store.cancel(job) == 'cancelled'
    assert store.get(job)['state'] == 'cancelled'


def test_terminal_state_cannot_be_cancelled(tmp_path):
    store = agent_jobs.JobStore(tmp_path / 'jobs.db')
    job = store.create('codex')
    store.transition(job, 'queued', 'running')
    store.transition(job, 'running', 'succeeded')
    with pytest.raises(ValueError):
        store.cancel(job)


def test_interrupt_stale_recovers_jobs_stranded_by_a_crash(tmp_path):
    path = tmp_path / 'jobs.db'
    store = agent_jobs.JobStore(path)
    job = store.create('codex')
    store.transition(job, 'queued', 'running')
    # Simulate a crash: the row keeps its 'running' state with an old heartbeat.
    with store.connect() as db:
        db.execute('UPDATE jobs SET updated_epoch=? WHERE id=?', (time.time() - 3600, job))
    fresh = store.create('claude')
    store.transition(fresh, 'queued', 'running')

    assert store.interrupt_stale(max_age_seconds=60) == 1
    assert store.get(job)['state'] == 'interrupted'
    assert store.get(fresh)['state'] == 'running'


def test_list_returns_newest_first_and_filters(tmp_path):
    store = agent_jobs.JobStore(tmp_path / 'jobs.db')
    first = store.create('codex')
    second = store.create('claude')
    with store.connect() as db:
        db.execute('UPDATE jobs SET updated_epoch=? WHERE id=?', (time.time() - 10, first))
        db.execute('UPDATE jobs SET updated_epoch=? WHERE id=?', (time.time(), second))

    jobs = store.list()
    assert [job['id'] for job in jobs] == [second, first]
    assert len(store.list(state='queued')) == 2
    assert store.list(state='running') == []


def test_store_uses_wal_and_versioned_schema(tmp_path):
    store = agent_jobs.JobStore(tmp_path / 'jobs.db')
    with store.connect() as db:
        mode = db.execute('PRAGMA journal_mode').fetchone()[0]
        version = db.execute('SELECT version FROM schema_version').fetchone()[0]
    assert str(mode).lower() == 'wal'
    assert version == agent_jobs.SCHEMA_VERSION


def test_terminal_states_are_declared():
    for state in ('succeeded', 'failed', 'timed_out', 'cancelled', 'interrupted'):
        assert state in agent_jobs.TERMINAL_STATES


# ─── remaining lifecycle errors ─────────────────────────────────────────────

def test_create_rejects_unknown_agent(tmp_path):
    with pytest.raises(ValueError):
        agent_jobs.JobStore(tmp_path / 'jobs.db').create('not-an-agent')


def test_get_unknown_job_raises_key_error(tmp_path):
    with pytest.raises(KeyError):
        agent_jobs.JobStore(tmp_path / 'jobs.db').get('missing')


def test_list_limit_is_clamped(tmp_path):
    store = agent_jobs.JobStore(tmp_path / 'jobs.db')
    store.create('codex')
    assert len(store.list(limit=0)) == 1        # minimo 1
    assert len(store.list(limit=10_000)) == 1   # maximo seguro


def test_run_marks_success_and_failure(tmp_path, monkeypatch):
    calls = []

    def fake_delegate(agent, prompt, repository, **kwargs):
        calls.append(kwargs)
        return {'agent': agent, 'returncode': 0, 'output': 'ok',
                'output_truncated': False, 'terminated': 'n/a', 'worktree': '/tmp/w'}

    monkeypatch.setattr(agents, 'delegate', fake_delegate)
    store = agent_jobs.JobStore(tmp_path / 'jobs.db')
    ok = store.run('codex', 'do it', str(tmp_path), consent=True,
                   max_output_bytes=50, allowed_roots=[str(tmp_path)])
    assert store.get(ok['job_id'])['state'] == 'succeeded'
    assert calls[0]['max_output_bytes'] == 50
    assert calls[0]['allowed_roots'] == [str(tmp_path)]

    def failing_delegate(*args, **kwargs):
        raise RuntimeError('agent exploded')

    monkeypatch.setattr(agents, 'delegate', failing_delegate)
    with pytest.raises(RuntimeError):
        store.run('codex', 'do it', str(tmp_path), consent=True)
    failed = [job for job in store.list() if job['state'] == 'failed']
    assert len(failed) == 1


# ─── runner guard rails ────────────────────────────────────────────────────

def _make_repo(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    (repo / 'file.txt').write_text('x', encoding='utf-8')
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t',
                    'add', 'file.txt'], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t',
                    'commit', '-qm', 'seed'], check=True)
    return repo


@pytest.mark.skipif(shutil.which('git') is None, reason='git required')
def test_delegate_success_returns_output_and_keeps_worktree(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    monkeypatch.setitem(agents.COMMANDS, 'codex', ('codex', '-c', 'print("done")'))
    original_which = shutil.which
    monkeypatch.setattr(agents.shutil, 'which',
                        lambda name: sys.executable if name == 'codex' else original_which(name))

    result = agents.delegate('codex', 'do work', str(repo), consent=True,
                             allowed_roots=[str(tmp_path)])
    try:
        assert result['returncode'] == 0
        assert 'done' in result['output']
        assert result['output_truncated'] is False
        assert result['terminated'] == 'n/a'
        assert Path(result['worktree']).is_dir()
    finally:
        shutil.rmtree(Path(result['worktree']).parent, ignore_errors=True)


def test_delegate_rejects_shell_wrappers(monkeypatch):
    monkeypatch.setattr(agents.shutil, 'which',
                        lambda name: r'C:\Users\u\AppData\Roaming\npm\codex.cmd')
    with pytest.raises(RuntimeError):
        agents.delegate('codex', 'review', '.', consent=True)


def test_delegate_reports_missing_executable(monkeypatch):
    monkeypatch.setattr(agents.shutil, 'which', lambda name: None)
    with pytest.raises(FileNotFoundError):
        agents.delegate('codex', 'review', '.', consent=True)


def test_delegate_requires_git(tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    repo.mkdir()
    original_which = shutil.which
    monkeypatch.setattr(agents.shutil, 'which',
                        lambda name: sys.executable if name == 'codex' else None)
    with pytest.raises(FileNotFoundError):
        agents.delegate('codex', 'review', str(repo), consent=True,
                        allowed_roots=[str(tmp_path)])
    assert original_which is not None


def test_delegate_rejects_unc_workspace(monkeypatch):
    original_which = shutil.which
    monkeypatch.setattr(agents.shutil, 'which',
                        lambda name: sys.executable if name == 'codex' else original_which(name))
    with pytest.raises(ValueError):
        agents.delegate('codex', 'review', r'\\server\share\repo', consent=True)


def test_delegate_validates_output_limit():
    with pytest.raises(ValueError):
        agents.delegate('codex', 'review', '.', consent=True, max_output_bytes=0)


@pytest.mark.skipif(sys.platform != 'win32', reason='taskkill fallback is Windows-specific')
def test_windows_tree_kill_falls_back_when_taskkill_is_missing(monkeypatch):
    process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT)
    monkeypatch.setattr(agents.shutil, 'which', lambda name: None)
    agents._kill_windows_tree(process)
    process.wait(timeout=10)
    assert process.poll() is not None


def test_windows_tree_kill_falls_back_when_taskkill_raises(monkeypatch):
    killed = []

    class FakeProcess:
        pid = 4242

        def kill(self):
            killed.append(True)

    def boom(*args, **kwargs):
        raise OSError('taskkill unavailable')

    monkeypatch.setattr(agents.shutil, 'which', lambda name: 'taskkill.exe')
    monkeypatch.setattr(agents.subprocess, 'run', boom)
    agents._kill_windows_tree(FakeProcess())
    assert killed == [True]


def test_terminate_tree_is_confirmed_for_an_already_dead_process():
    process = subprocess.Popen([sys.executable, '-c', 'pass'],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT)
    process.wait(timeout=20)
    assert agents._terminate_tree(process) == 'confirmed'


def test_posix_branch_signals_the_process_group(monkeypatch):
    calls = []

    class FakeProcess:
        pid = 1234

        @staticmethod
        def poll():
            return None

        @staticmethod
        def wait(timeout=None):
            return 0

    monkeypatch.setattr(agents.os, 'getpgid', lambda pid: 99, raising=False)
    monkeypatch.setattr(agents.os, 'killpg', lambda pgid, sig: calls.append(('killpg', sig)), raising=False)
    assert agents._terminate_tree(FakeProcess(), platform='linux') == 'confirmed'
    assert calls == [('killpg', 15)]


def test_posix_branch_escalates_when_the_group_ignores_sigterm(monkeypatch):
    calls = []

    class StubbornProcess:
        pid = 77

        def __init__(self):
            self.waits = 0

        @staticmethod
        def poll():
            return None

        def wait(self, timeout=None):
            self.waits += 1
            if self.waits == 1:
                raise subprocess.TimeoutExpired('x', timeout)
            return 0

    monkeypatch.setattr(agents.os, 'getpgid', lambda pid: 88, raising=False)
    monkeypatch.setattr(agents.os, 'killpg', lambda pgid, sig: calls.append(sig), raising=False)
    assert agents._terminate_tree(StubbornProcess(), platform='linux') == 'confirmed'
    assert calls == [15, 9]


def test_terminate_tree_reports_unknown_when_it_cannot_confirm(monkeypatch):
    class NeverDies:
        pid = 5

        @staticmethod
        def poll():
            return None

        @staticmethod
        def terminate():
            return None

        @staticmethod
        def kill():
            return None

        @staticmethod
        def wait(timeout=None):
            raise subprocess.TimeoutExpired('x', timeout)

    monkeypatch.setattr(agents, '_kill_windows_tree', lambda process: None)
    assert agents._terminate_tree(NeverDies(), platform='win32') == 'unknown'


def test_posix_falls_back_to_terminate_when_the_group_is_gone(monkeypatch):
    calls = []

    class Orphan:
        pid = 9

        @staticmethod
        def poll():
            return None

        @staticmethod
        def terminate():
            calls.append('terminate')

        @staticmethod
        def wait(timeout=None):
            return 0

    def no_group(pid):
        raise ProcessLookupError('gone')

    monkeypatch.setattr(agents.os, 'getpgid', no_group, raising=False)
    monkeypatch.setattr(agents.os, 'killpg', lambda pgid, sig: None, raising=False)
    assert agents._terminate_tree(Orphan(), platform='linux') == 'confirmed'
    assert calls == ['terminate']


def test_posix_escalation_falls_back_to_kill_when_the_group_is_gone(monkeypatch):
    calls = []

    class Orphan:
        pid = 11

        def __init__(self):
            self.waits = 0

        @staticmethod
        def poll():
            return None

        @staticmethod
        def kill():
            calls.append('kill')

        def wait(self, timeout=None):
            self.waits += 1
            if self.waits == 1:
                raise subprocess.TimeoutExpired('x', timeout)
            return 0

    def killpg(pgid, sig):
        calls.append(('killpg', sig))
        if sig == 9:                       # the group is already gone
            raise ProcessLookupError('gone')

    monkeypatch.setattr(agents.os, 'getpgid', lambda pid: 12, raising=False)
    monkeypatch.setattr(agents.os, 'killpg', killpg, raising=False)
    assert agents._terminate_tree(Orphan(), platform='linux') == 'confirmed'
    assert calls == [('killpg', 15), ('killpg', 9), 'kill']


def test_windows_kill_swallows_oserror(monkeypatch):
    class Stubborn:
        pid = 3

        @staticmethod
        def kill():
            raise OSError('already gone')

    monkeypatch.setattr(agents.shutil, 'which', lambda name: None)
    agents._kill_windows_tree(Stubborn())   # must not raise


# ─── F1/S6 — worktree cleanup must never destroy uncommitted work ───────────

@pytest.mark.skipif(shutil.which('git') is None, reason='git required')
def test_cleanup_removes_a_clean_worktree(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    monkeypatch.setitem(agents.COMMANDS, 'codex', ('codex', '-c', 'print("done")'))
    original_which = shutil.which
    monkeypatch.setattr(agents.shutil, 'which',
                        lambda name: sys.executable if name == 'codex' else original_which(name))
    result = agents.delegate('codex', 'do work', str(repo), consent=True,
                             allowed_roots=[str(tmp_path)])
    worktree = Path(result['worktree'])
    assert worktree.is_dir()

    outcome = agents.cleanup_worktree(worktree)
    assert outcome['ok'] is True and outcome['removed'] is True
    assert not worktree.parent.exists()


@pytest.mark.skipif(shutil.which('git') is None, reason='git required')
def test_cleanup_refuses_to_destroy_uncommitted_changes(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    monkeypatch.setitem(agents.COMMANDS, 'codex', ('codex', '-c', 'print("done")'))
    original_which = shutil.which
    monkeypatch.setattr(agents.shutil, 'which',
                        lambda name: sys.executable if name == 'codex' else original_which(name))
    result = agents.delegate('codex', 'do work', str(repo), consent=True,
                             allowed_roots=[str(tmp_path)])
    worktree = Path(result['worktree'])
    try:
        (worktree / 'agent-output.txt').write_text('work in progress', encoding='utf-8')
        outcome = agents.cleanup_worktree(worktree)
        assert outcome['ok'] is False
        assert outcome['removed'] is False
        assert outcome['changes']
        assert worktree.is_dir()          # nothing was destroyed

        forced = agents.cleanup_worktree(worktree, force=True)
        assert forced['removed'] is True
    finally:
        shutil.rmtree(worktree.parent, ignore_errors=True)


def test_cleanup_rejects_paths_it_did_not_create(tmp_path):
    with pytest.raises(ValueError):
        agents.cleanup_worktree(tmp_path / 'workspace')


def test_cleanup_reports_when_the_directory_is_already_gone(tmp_path):
    parent = tmp_path / 'ai-bridge-gone'
    parent.mkdir()
    outcome = agents.cleanup_worktree(parent / 'workspace')
    assert outcome == {'ok': True, 'removed': False, 'reason': 'worktree ausente'}


def test_cleanup_works_without_git(tmp_path, monkeypatch):
    parent = tmp_path / 'ai-bridge-nogit'
    worktree = parent / 'workspace'
    worktree.mkdir(parents=True)
    monkeypatch.setattr(agents.shutil, 'which', lambda name: None)
    outcome = agents.cleanup_worktree(worktree)
    assert outcome['ok'] is True and outcome['removed'] is True
    assert not parent.exists()


def test_git_helpers_degrade_when_the_command_fails(tmp_path, monkeypatch):
    plain = tmp_path / 'plain-dir'
    plain.mkdir()

    def boom(*args, **kwargs):
        raise OSError('git exploded')

    monkeypatch.setattr(agents.subprocess, 'run', boom)
    assert agents._main_repo_of(plain) == ''
    assert agents._worktree_changes(plain) == []


def test_git_helpers_zero_out_when_git_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(agents.shutil, 'which', lambda name: None)
    assert agents._main_repo_of(tmp_path) == ''
    assert agents._worktree_changes(tmp_path) == []

