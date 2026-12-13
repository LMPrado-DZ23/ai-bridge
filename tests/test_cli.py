"""CLI (F4): JSON, exit codes estáveis e nenhum segredo na saída.

Cada caso sobe um processo real (`python -m ai_bridge.cli`) com um banco de
jobs temporário — a CLI nunca toca o diretório do usuário nos testes.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args, db=None):
    env = dict(os.environ)
    env['PYTHONPATH'] = str(ROOT)
    env['AI_BRIDGE_JOBS_DB'] = str(db or (ROOT / '.tmpdir' / 'cli-test.db'))
    completed = subprocess.run([sys.executable, '-m', 'ai_bridge.cli', *args],
                               cwd=str(ROOT), env=env, capture_output=True,
                               encoding='utf-8', errors='replace', timeout=180)
    return completed


@pytest.fixture
def db(tmp_path):
    return tmp_path / 'jobs.db'


def test_doctor_reports_environment_as_json(db):
    result = run_cli('doctor', '--json', db=db)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload['schema'] == 'ai_bridge.doctor/v1'
    assert payload['execution_enabled'] is False
    assert payload['ok'] is True
    assert isinstance(payload['agents'], list)
    assert payload['python']


def test_agents_list_json_contract(db):
    result = run_cli('agents', 'list', '--json', db=db)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload['schema'] == 'ai_bridge.agents/v1'
    assert payload['counts']['total'] == len(payload['agents'])
    for agent in payload['agents']:
        assert set(agent) == {'id', 'label', 'state', 'installed', 'version',
                              'version_status', 'via', 'reason'}
        assert 'launch' not in agent            # argv/script não vaza para a CLI


def test_agents_text_does_not_print_messages_as_versions(db):
    result = run_cli('agents', 'list', db=db)
    assert result.returncode == 0
    for line in result.stdout.splitlines():
        if 'copilot' in line:
            assert 'was not found' not in line


def test_jobs_list_on_empty_database(db):
    result = run_cli('jobs', 'list', '--json', db=db)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload['count'] == 0
    assert payload['jobs'] == []
    assert payload['execution_enabled'] is False


def test_jobs_status_unknown_id_exits_3(db):
    result = run_cli('jobs', 'status', 'nao-existe', '--json', db=db)
    assert result.returncode == 3
    payload = json.loads(result.stdout)
    assert payload['ok'] is False


def test_jobs_cancel_queued_job(db):
    from ai_bridge.agent_jobs import JobStore
    job = JobStore(db).create('codex')

    result = run_cli('jobs', 'cancel', job, '--json', db=db)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['state'] == 'cancelled'
    assert JobStore(db).get(job)['state'] == 'cancelled'


def test_jobs_cancel_is_idempotent_in_the_sense_of_reporting_state(db):
    from ai_bridge.agent_jobs import JobStore
    job = JobStore(db).create('codex')
    JobStore(db).cancel(job)
    result = run_cli('jobs', 'cancel', job, '--json', db=db)
    assert result.returncode == 1                       # não é cancelável de novo
    assert 'não é possível' in json.loads(result.stdout)['error']


def test_jobs_result_states_output_is_not_retained(db):
    from ai_bridge.agent_jobs import JobStore
    job = JobStore(db).create('codex')
    result = run_cli('jobs', 'result', job, '--json', db=db)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload['output_retained'] is False
    assert 'não é persistida' in payload['note']


def test_usage_error_exits_2(db):
    result = run_cli('jobs', 'inexistente', db=db)
    assert result.returncode == 2


def test_cli_exposes_mcp_serve(db):
    top = run_cli('--help', db=db)
    assert 'mcp' in top.stdout
    serve = run_cli('mcp', 'serve', '--help', db=db)
    assert serve.returncode == 0
    assert 'stdio' in serve.stdout.lower()


def test_help_is_available(db):
    result = run_cli('--help', db=db)
    assert result.returncode == 0
    assert 'doctor' in result.stdout and 'agents' in result.stdout and 'jobs' in result.stdout


@pytest.mark.parametrize('command', [('doctor', '--json'), ('agents', 'list', '--json')])
def test_cli_output_carries_no_secret_material(command, db):
    env = dict(os.environ, OPENAI_API_KEY='sk-nao-deve-aparecer-123',
               ANTHROPIC_API_KEY='sk-ant-nao-deve-aparecer-456')
    env['PYTHONPATH'] = str(ROOT)
    env['AI_BRIDGE_JOBS_DB'] = str(db)
    result = subprocess.run([sys.executable, '-m', 'ai_bridge.cli', *command],
                            cwd=str(ROOT), env=env, capture_output=True,
                            encoding='utf-8', errors='replace', timeout=180)
    assert 'sk-nao-deve-aparecer' not in result.stdout + result.stderr
    assert 'sk-ant-nao-deve-aparecer' not in result.stdout + result.stderr


def test_jobs_prune_dry_run_then_real(db):
    import time

    from ai_bridge.agent_jobs import JobStore

    store = JobStore(db)
    old = store.create('codex')
    store.transition(old, 'queued', 'running')
    store.transition(old, 'running', 'failed')
    with store.connect() as conn:
        conn.execute("UPDATE jobs SET updated_epoch=? WHERE id=?",
                     (time.time() - 40 * 86400, old))

    dry = run_cli('jobs', 'prune', '--dry-run', '--json', db=db)
    assert dry.returncode == 0, dry.stderr
    assert json.loads(dry.stdout)['removed'] == 1
    assert JobStore(db).get(old)['state'] == 'failed'      # dry-run não apaga

    real = run_cli('jobs', 'prune', '--json', db=db)
    assert json.loads(real.stdout)['removed'] == 1
    with pytest.raises(KeyError):
        JobStore(db).get(old)


def test_jobs_prune_reports_the_real_remaining_count(db):
    from ai_bridge.agent_jobs import JobStore

    store = JobStore(db)
    for _ in range(3):
        store.create('codex')
    out = run_cli('jobs', 'prune', '--dry-run', '--json', db=db)
    assert json.loads(out.stdout)['remaining'] == 3


# ─── handoff portátil (F5) ────────────────────────────────────────────────

def test_handoff_export_and_validate_roundtrip(db, tmp_path):
    target = tmp_path / 'handoff.json'
    exported = run_cli('handoff', 'export', '--objective', 'revisar soma',
                       '--decision', 'usar +', '--pending', 'rodar testes',
                       '--no-diff', '--out', str(target), '--json', db=db)
    assert exported.returncode == 0, exported.stderr
    payload = json.loads(target.read_text(encoding='utf-8'))
    assert payload['schema'] == 'ai_bridge.handoff/v1'
    assert payload['decisions'] == ['usar +']
    assert json.loads(exported.stdout)['summary']['sha256'] == payload['sha256']

    validated = run_cli('handoff', 'validate', str(target), '--json', db=db)
    assert validated.returncode == 0, validated.stderr
    assert json.loads(validated.stdout)['ok'] is True


def test_handoff_validate_detects_tampering(db, tmp_path):
    target = tmp_path / 'handoff.json'
    run_cli('handoff', 'export', '--objective', 'x', '--no-diff',
            '--out', str(target), db=db)
    payload = json.loads(target.read_text(encoding='utf-8'))
    payload['objective'] = 'outro objetivo'
    target.write_text(json.dumps(payload), encoding='utf-8')

    result = run_cli('handoff', 'validate', str(target), '--json', db=db)
    assert result.returncode == 1
    assert 'hash' in json.loads(result.stdout)['error']


def test_handoff_validate_missing_file_exits_3(db, tmp_path):
    result = run_cli('handoff', 'validate', str(tmp_path / 'nao-existe.json'), db=db)
    assert result.returncode == 3


def test_handoff_export_rejects_empty_objective(db, tmp_path):
    result = run_cli('handoff', 'export', '--objective', '  ',
                     '--out', str(tmp_path / 'x.json'), '--json', db=db)
    assert result.returncode == 1
    assert 'objetivo' in json.loads(result.stdout)['error']


# ─── revisão estruturada (F5) ─────────────────────────────────────────────

def _findings_file(tmp_path, findings):
    target = tmp_path / 'findings.json'
    target.write_text(json.dumps(findings), encoding='utf-8')
    return target


def test_review_check_dedupes_and_reports(db, tmp_path):
    target = _findings_file(tmp_path, [
        {'severity': 'high', 'file': 'app.py', 'line': 1,
         'evidence': 'return a - b', 'confidence': 0.8, 'message': 'soma'},
        {'severity': 'high', 'file': 'app.py', 'line': 1,
         'evidence': 'return a - b', 'confidence': 0.9, 'message': 'soma'},
    ])
    result = run_cli('review', 'check', str(target), '--workspace', str(tmp_path),
                     '--json', db=db)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload['total'] == 1                    # duplicado agregado
    assert payload['findings'][0]['confidence'] == 0.9


def test_review_check_flags_unverified_line(db, tmp_path):
    (tmp_path / 'app.py').write_text('a\nb\n', encoding='utf-8')
    target = _findings_file(tmp_path, [
        {'severity': 'medium', 'file': 'app.py', 'line': 99, 'evidence': 'x'}])
    result = run_cli('review', 'check', str(target), '--workspace', str(tmp_path),
                     '--json', db=db)
    payload = json.loads(result.stdout)
    assert payload['counts']['unverified'] == 1
    assert payload['findings'][0]['line_status'] == 'line_out_of_range'


def test_review_check_fail_on_critical(db, tmp_path):
    target = _findings_file(tmp_path, [
        {'severity': 'critical', 'file': 'app.py', 'line': 1, 'evidence': 'x'}])
    failing = run_cli('review', 'check', str(target), '--workspace', str(tmp_path),
                      '--fail-on', 'critical', '--json', db=db)
    assert failing.returncode == 1
    passing = run_cli('review', 'check', str(target), '--workspace', str(tmp_path),
                      '--json', db=db)
    assert passing.returncode == 0


def test_review_check_rejects_invalid_finding(db, tmp_path):
    target = _findings_file(tmp_path, [
        {'severity': 'high', 'file': 'app.py', 'line': 0, 'evidence': 'x'}])
    result = run_cli('review', 'check', str(target), '--workspace', str(tmp_path), db=db)
    assert result.returncode == 1
    assert 'linha' in result.stdout.lower() or 'invalid' in result.stdout.lower()


def test_review_check_missing_file_exits_3(db, tmp_path):
    assert run_cli('review', 'check', str(tmp_path / 'nada.json'), db=db).returncode == 3


def test_review_check_markdown_output(db, tmp_path):
    target = _findings_file(tmp_path, [
        {'severity': 'low', 'file': 'app.py', 'line': 1, 'evidence': 'x',
         'remediation': 'ajustar'}])
    result = run_cli('review', 'check', str(target), '--workspace', str(tmp_path),
                     '--markdown', db=db)
    assert result.returncode == 0
    assert '## Revisão' in result.stdout
    assert 'ajustar' in result.stdout


# ─── consenso adversarial (F5) ────────────────────────────────────────────

def _opinions_file(tmp_path, opinions):
    target = tmp_path / 'opinions.json'
    target.write_text(json.dumps(opinions), encoding='utf-8')
    return target


def _opinion(reviewer, verdict='approve', findings=()):
    return {'reviewer': reviewer, 'verdict': verdict, 'confidence': 0.8,
            'findings': list(findings)}


def test_consensus_approved_exits_zero(db, tmp_path):
    target = _opinions_file(tmp_path, [_opinion('a'), _opinion('b')])
    result = run_cli('consensus', 'check', str(target), '--json', db=db)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload['decision'] == 'approved'
    assert payload['auto_merge'] is False


def test_consensus_divergent_exits_blocked(db, tmp_path):
    target = _opinions_file(tmp_path, [_opinion('a'), _opinion('b', 'reject')])
    result = run_cli('consensus', 'check', str(target), '--json', db=db)
    assert result.returncode == 4
    assert json.loads(result.stdout)['decision'] == 'divergent'


def test_consensus_rejected_exits_one(db, tmp_path):
    target = _opinions_file(tmp_path, [_opinion('a', 'reject'), _opinion('b', 'reject')])
    assert run_cli('consensus', 'check', str(target), '--json', db=db).returncode == 1


def test_consensus_insufficient_exits_blocked(db, tmp_path):
    target = _opinions_file(tmp_path, [_opinion('a')])
    result = run_cli('consensus', 'check', str(target), '--json', db=db)
    assert result.returncode == 4
    assert json.loads(result.stdout)['decision'] == 'insufficient'


def test_consensus_critical_finding_rejects_against_unanimous_approval(db, tmp_path):
    critical = {'severity': 'critical', 'file': 'app.py', 'line': 1, 'evidence': 'x'}
    target = _opinions_file(tmp_path, [
        _opinion('a', findings=[critical]), _opinion('b')])
    result = run_cli('consensus', 'check', str(target), '--json', db=db)
    assert result.returncode == 1
    assert json.loads(result.stdout)['decision'] == 'rejected'


def test_consensus_markdown_has_single_top_heading(db, tmp_path):
    target = _opinions_file(tmp_path, [
        _opinion('a', findings=[{'severity': 'low', 'file': 'app.py', 'line': 1,
                                 'evidence': 'x'}]),
        _opinion('b')])
    result = run_cli('consensus', 'check', str(target), '--markdown', db=db)
    assert result.returncode == 0
    assert result.stdout.count('## Consenso') == 1
    assert '## Revisão' not in result.stdout


def test_consensus_duplicate_reviewer_is_refused(db, tmp_path):
    target = _opinions_file(tmp_path, [_opinion('a'), _opinion('a', 'reject')])
    result = run_cli('consensus', 'check', str(target), '--json', db=db)
    assert result.returncode == 1
    assert 'duplicado' in json.loads(result.stdout)['error']


def test_consensus_missing_file_exits_3(db, tmp_path):
    assert run_cli('consensus', 'check', str(tmp_path / 'x.json'), db=db).returncode == 3


# ─── workflow DAG (F5) ────────────────────────────────────────────────────

def _workflow_file(tmp_path, payload):
    target = tmp_path / 'workflow.json'
    target.write_text(json.dumps(payload), encoding='utf-8')
    return target


def test_workflow_validate_plans_waves(db, tmp_path):
    target = _workflow_file(tmp_path, {'name': 'demo', 'tasks': [
        {'id': 'plan', 'objective': 'planejar'},
        {'id': 'impl', 'objective': 'implementar', 'depends_on': ['plan']},
        {'id': 'review', 'objective': 'revisar', 'depends_on': ['impl']},
        {'id': 'docs', 'objective': 'documentar', 'depends_on': ['impl']},
    ]})
    result = run_cli('workflow', 'validate', str(target), '--json', db=db)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload['waves'] == [['plan'], ['impl'], ['review', 'docs']]
    assert payload['executed'] is False
    assert payload['requires_human_approval'] is True


def test_workflow_validate_refuses_executable_keys(db, tmp_path):
    target = _workflow_file(tmp_path, {'tasks': [
        {'id': 'a', 'objective': 'x', 'command': 'rm -rf /'}]})
    result = run_cli('workflow', 'validate', str(target), '--json', db=db)
    assert result.returncode == 1
    assert 'command' in json.loads(result.stdout)['error']


def test_workflow_validate_detects_cycle(db, tmp_path):
    target = _workflow_file(tmp_path, {'tasks': [
        {'id': 'a', 'objective': 'x', 'depends_on': ['b']},
        {'id': 'b', 'objective': 'y', 'depends_on': ['a']}]})
    result = run_cli('workflow', 'validate', str(target), '--json', db=db)
    assert result.returncode == 1
    assert 'ciclo' in json.loads(result.stdout)['error']


def test_workflow_validate_refuses_retry_without_idempotency(db, tmp_path):
    target = _workflow_file(tmp_path, {'tasks': [
        {'id': 'a', 'objective': 'x', 'retries': 2}]})
    result = run_cli('workflow', 'validate', str(target), '--json', db=db)
    assert result.returncode == 1
    assert 'idempotente' in json.loads(result.stdout)['error']


def test_workflow_markdown_output(db, tmp_path):
    target = _workflow_file(tmp_path, {'name': 'md', 'tasks': [
        {'id': 'a', 'objective': 'x'}]})
    result = run_cli('workflow', 'validate', str(target), '--markdown', db=db)
    assert result.returncode == 0
    assert '## Workflow — md' in result.stdout
    assert '**não**' in result.stdout


def test_workflow_missing_file_exits_3(db, tmp_path):
    assert run_cli('workflow', 'validate', str(tmp_path / 'nada.json'), db=db).returncode == 3


# ─── workspaces (F6) ─────────────────────────────────────────────────────

@pytest.fixture
def ws_store(tmp_path, monkeypatch):
    file = tmp_path / 'workspaces.json'
    monkeypatch.setenv('AI_BRIDGE_WORKSPACES_FILE', str(file))
    return file


def test_workspaces_add_list_remove(db, tmp_path, ws_store):
    folder = tmp_path / 'projeto'
    folder.mkdir()
    added = run_cli('workspaces', 'add', str(folder), '--json', db=db)
    assert added.returncode == 0, added.stderr
    assert json.loads(added.stdout)['workspace']['exists'] is True

    listed = run_cli('workspaces', 'list', '--json', db=db)
    payload = json.loads(listed.stdout)
    assert payload['count'] == 1
    assert payload['workspaces'][0]['path'].endswith('projeto')

    removed = run_cli('workspaces', 'remove', str(folder), '--json', db=db)
    assert removed.returncode == 0
    assert json.loads(run_cli('workspaces', 'list', '--json', db=db).stdout)['count'] == 0


def test_workspaces_add_invalid_path_exits_1(db, tmp_path, ws_store):
    result = run_cli('workspaces', 'add', str(tmp_path / 'nao-existe'), '--json', db=db)
    assert result.returncode == 1
    assert 'não existe' in json.loads(result.stdout)['error']


def test_workspaces_remove_unknown_exits_1(db, tmp_path, ws_store):
    folder = tmp_path / 'x'
    folder.mkdir()
    assert run_cli('workspaces', 'remove', str(folder), db=db).returncode == 1


def test_workspaces_list_empty(db, ws_store):
    payload = json.loads(run_cli('workspaces', 'list', '--json', db=db).stdout)
    assert payload == {'ok': True, 'count': 0, 'workspaces': []}
