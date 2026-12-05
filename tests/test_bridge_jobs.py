"""Contrato de Tarefas no desktop (UX1 backend): leitura, cancelamento e prévia.

Nada aqui executa um agente: a prévia monta o plano e a submissão está
bloqueada por política.
"""
import json
from pathlib import Path

import pytest

from ai_bridge import agent_registry, execution_policy, runtime
from ai_bridge.adapters.contract import LaunchPlan
from ai_bridge.agent_jobs import JobStore
from ai_bridge.bridge import Bridge

CODEX_PLAN = LaunchPlan(executable='node', extra_args=('codex.js',), via='node-shim',
                        script='codex.js')
CODEX_CAPS = {'flags': {'exec': True, 'review': True, '--sandbox': True},
              'modes': {'review': True, 'delegate': True}}


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv('AI_BRIDGE_JOBS_DB', str(tmp_path / 'jobs.db'))
    return tmp_path / 'jobs.db'


def test_get_jobs_empty(isolated_db):
    payload = Bridge().get_jobs()
    assert payload['ok'] is True
    assert payload['count'] == 0
    assert payload['jobs'] == []
    assert payload['execution_enabled'] is False


def test_get_jobs_lists_seeded_job(isolated_db):
    job = JobStore(isolated_db).create('codex')
    payload = Bridge().get_jobs()
    assert payload['count'] == 1
    assert payload['jobs'][0]['id'] == job
    assert 'prompt' not in payload['jobs'][0]


def test_get_job_missing_is_reported(isolated_db):
    payload = Bridge().get_job('nao-existe')
    assert payload['ok'] is False
    assert 'não encontrado' in payload['error']


def test_cancel_job_queued_then_second_attempt_fails(isolated_db):
    job = JobStore(isolated_db).create('codex')
    first = Bridge().cancel_job(job)
    assert first == {'ok': True, 'id': job, 'state': 'cancelled'}
    second = Bridge().cancel_job(job)
    assert second['ok'] is False
    assert 'não é possível cancelar' in second['error']


def test_cancel_job_missing(isolated_db):
    payload = Bridge().cancel_job('nao-existe')
    assert payload['ok'] is False


# ─── prévia ────────────────────────────────────────────────────────────────

@pytest.fixture
def fake_codex(monkeypatch):
    monkeypatch.setattr(agent_registry, 'launch_plan', lambda *a, **k: CODEX_PLAN)
    monkeypatch.setattr(agent_registry, 'probe_capabilities',
                        lambda *a, **k: dict(CODEX_CAPS))
    return monkeypatch


def test_preview_builds_the_plan_without_executing(tmp_path, fake_codex):
    payload = Bridge().preview_agent_run('codex', 'delegate', str(tmp_path), 'revise o diff')
    assert payload['ok'] is True
    assert payload['executed'] is False
    assert payload['execution_enabled'] is False
    assert payload['argv'][-1] == '-'          # prompt por stdin
    assert payload['stdin_prompt'] is True
    assert payload['prompt_bytes'] == len('revise o diff'.encode())
    assert payload['blocked_reason']            # explica o gate
    assert 'revise o diff' not in ' '.join(payload['argv'])


def test_preview_surfaces_unsupported_mode(tmp_path, fake_codex):
    payload = Bridge().preview_agent_run('claude', 'review', str(tmp_path), 'revise')
    assert payload['ok'] is False or payload['blocked_reason']
    # claude não tem modo review: deve vir erro com os modos disponíveis
    assert payload['ok'] is False
    assert 'modes' in payload


def test_preview_rejects_bad_workspace(fake_codex, tmp_path):
    payload = Bridge().preview_agent_run('codex', 'delegate',
                                         str(tmp_path / 'nao-existe'), 'p')
    assert payload['ok'] is False


def test_preview_explains_workspace_outside_active_policy(monkeypatch, fake_codex, tmp_path):
    allowed_root = tmp_path / 'allowed'
    allowed_root.mkdir()
    requested_root = tmp_path / 'requested'
    requested_root.mkdir()
    policy = execution_policy.ExecutionPolicy(
        enabled=True,
        agents=('codex', 'claude'),
        workspace_roots=(str(allowed_root),),
        source='test-policy',
    )
    monkeypatch.setattr(runtime, 'current_policy', lambda: policy)

    payload = Bridge().preview_agent_run(
        'codex', 'delegate', str(requested_root), 'revise o diff')

    assert payload['ok'] is True
    assert payload['execution_enabled'] is True
    assert payload['policy_request_allowed'] is False
    assert payload['policy_workspace_roots'] == [str(allowed_root)]
    assert payload['blocked_reason'] == 'workspace fora das raízes autorizadas'


def test_preview_rejects_empty_prompt(tmp_path, fake_codex):
    payload = Bridge().preview_agent_run('codex', 'delegate', str(tmp_path), '   ')
    assert payload['ok'] is False


# ─── submissão ─────────────────────────────────────────────────────────────

def test_submit_is_blocked_while_execution_is_disabled(tmp_path):
    payload = Bridge().submit_agent_run('codex', 'delegate', str(tmp_path), 'p', approved=True)
    assert payload['ok'] is False
    assert payload['blocked'] is True
    assert payload['execution_enabled'] is False


# ─── ciclo de vida: recuperação no início e parada limpa ───────────────────

def test_recover_jobs_marks_stale_running_as_interrupted(isolated_db):
    import time

    store = JobStore(isolated_db)
    job = store.create('codex')
    store.claim_next(lease_seconds=0.2)
    time.sleep(0.3)

    result = Bridge().recover_jobs()
    assert result == {'ok': True, 'recovered': 1}
    assert store.get(job)['state'] == 'interrupted'


def test_recover_jobs_is_quiet_when_there_is_nothing_to_do(isolated_db):
    assert Bridge().recover_jobs() == {'ok': True, 'recovered': 0}


def test_quit_stops_the_supervisor(monkeypatch):
    from ai_bridge import runtime

    stopped = []
    monkeypatch.setattr(runtime, 'shutdown', lambda: stopped.append(True))
    result = Bridge().quit()
    assert stopped == [True]
    assert result['ok'] is True


def test_quit_survives_a_broken_supervisor(monkeypatch):
    from ai_bridge import runtime

    def explode():
        raise RuntimeError('supervisor quebrado')

    monkeypatch.setattr(runtime, 'shutdown', explode)
    assert Bridge().quit()['ok'] is True        # fechar o app nunca pode falhar


def test_entry_recovers_jobs_before_showing_the_window():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / 'entry.py').read_text(encoding='utf-8')
    assert 'bridge.recover_jobs()' in source
    assert source.index('recover_jobs') < source.index('webview.start')


# ─── F6 backend: revisão, consenso, workflow e handoff ────────────────────

def _finding(**overrides):
    base = {'severity': 'high', 'file': 'app.py', 'line': 1,
            'evidence': 'return a - b', 'remediation': 'usar +', 'confidence': 0.8}
    base.update(overrides)
    return base


def test_analyze_review_dedupes_and_renders(tmp_path):
    (tmp_path / 'app.py').write_text('a\nb\n', encoding='utf-8')
    result = Bridge().analyze_review([_finding(), _finding()], str(tmp_path))
    assert result['ok'] is True
    assert result['total'] == 1
    assert result['findings'][0]['line_status'] == 'verified'
    assert '## Revisão' in result['markdown']


def test_analyze_review_accepts_json_string(tmp_path):
    (tmp_path / 'app.py').write_text('a\n', encoding='utf-8')
    result = Bridge().analyze_review(json.dumps([_finding()]), str(tmp_path))
    assert result['ok'] is True


def test_analyze_review_reports_invalid_input():
    result = Bridge().analyze_review([{'severity': 'high'}], '')
    assert result['ok'] is False
    assert result['error']                      # mensagem clara, sem exceção na UI


def test_synthesize_consensus_marks_human_approval(tmp_path):
    opinions = [{'reviewer': 'a', 'verdict': 'approve', 'confidence': 0.9},
                {'reviewer': 'b', 'verdict': 'reject', 'confidence': 0.9}]
    result = Bridge().synthesize_consensus(opinions, str(tmp_path))
    assert result['ok'] is True
    assert result['decision'] == 'divergent'
    assert result['auto_merge'] is False
    assert '### Divergências' in result['markdown']


def test_synthesize_consensus_rejects_single_reviewer(tmp_path):
    result = Bridge().synthesize_consensus([{'reviewer': 'a', 'verdict': 'approve'}],
                                           str(tmp_path))
    assert result['decision'] == 'insufficient'


def test_plan_workflow_never_executes():
    result = Bridge().plan_workflow({'tasks': [
        {'id': 'a', 'objective': 'x'},
        {'id': 'b', 'objective': 'y', 'depends_on': ['a']}]})
    assert result['ok'] is True
    assert result['waves'] == [['a'], ['b']]
    assert result['executed'] is False


def test_plan_workflow_refuses_executable_key():
    result = Bridge().plan_workflow({'tasks': [
        {'id': 'a', 'objective': 'x', 'command': 'rm -rf /'}]})
    assert result['ok'] is False
    assert 'command' in result['error']


def test_export_handoff_writes_a_restricted_file(tmp_path, monkeypatch):
    import stat
    import sys

    from ai_bridge import context_exchange as cx

    monkeypatch.setattr(cx, 'handoff_path', lambda: tmp_path / 'handoffs')
    (tmp_path / 'app.py').write_text('a\n', encoding='utf-8')
    result = Bridge().export_handoff('revisar', str(tmp_path), decisions=['x'])
    assert result['ok'] is True
    target = Path(result['path'])
    assert target.is_file()
    if sys.platform != 'win32':
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert json.loads(target.read_text(encoding='utf-8'))['schema'] == cx.SCHEMA


def test_export_handoff_rejects_missing_workspace(tmp_path):
    result = Bridge().export_handoff('x', str(tmp_path / 'nao-existe'))
    assert result['ok'] is False


# ─── F6 backend: painel MCP ───────────────────────────────────────────────

def test_mcp_status_lists_tools_without_executing():
    result = Bridge().get_mcp_status()
    assert result['ok'] is True
    assert result['transport'] == 'stdio'
    # R2 acrescentou as ferramentas de resultados (list/get/delete).
    assert len(result['tools']) == 11
    nomes = {tool['name'] for tool in result['tools']}
    assert {'bridge_results_list', 'bridge_result_get', 'bridge_result_delete'} <= nomes
    assert all(tool['name'].startswith('bridge_') for tool in result['tools'])
    assert {tool['kind'] for tool in result['tools']} == {'read', 'mutate'}


def test_mcp_status_reports_sdk_availability():
    from ai_bridge import mcp_server

    status = mcp_server.sdk_status()
    assert isinstance(status['available'], bool)
    if status['available']:
        assert status['version']


def test_mcp_status_never_enables_execution():
    from ai_bridge import mcp_server

    assert mcp_server.catalog()['execution_enabled'] is False


# ─── F6 backend: workspaces ──────────────────────────────────────────────

def test_workspaces_roundtrip_through_the_bridge(tmp_path, monkeypatch):
    monkeypatch.setenv('AI_BRIDGE_WORKSPACES_FILE', str(tmp_path / 'ws.json'))
    folder = tmp_path / 'projeto'
    folder.mkdir()

    added = Bridge().add_workspace(str(folder), label='Projeto')
    assert added['ok'] is True
    assert added['workspace']['label'] == 'Projeto'

    listing = Bridge().get_workspaces()
    assert listing['count'] == 1

    assert Bridge().remove_workspace(str(folder))['ok'] is True
    assert Bridge().get_workspaces()['count'] == 0


def test_add_workspace_reports_invalid_path(tmp_path, monkeypatch):
    monkeypatch.setenv('AI_BRIDGE_WORKSPACES_FILE', str(tmp_path / 'ws.json'))
    result = Bridge().add_workspace(str(tmp_path / 'nao-existe'))
    assert result['ok'] is False
    assert 'não existe' in result['error']


# ─── F9: nenhum segredo atravessa a ponte para o JS ──────────────────────

def test_state_never_returns_the_api_key():
    """A UI precisa de `has_key`, nunca da chave."""
    from ai_bridge import config

    secret = 'sk-probe-DEADBEEF-1234567890'
    config.save({'providers': [{'name': 'probe', 'base_url': 'https://api.example.com',
                                'api_key': secret, 'protocol': 'openai',
                                'models': [{'id': 'm1', 'label': 'M1'}]}],
                 'targets': [], 'settings': {}})

    rendered = json.dumps(Bridge().state(), default=str)
    assert secret not in rendered
    provider = json.loads(rendered)['providers'][0]
    # A UI recebe no máximo o estado da credencial, nunca o valor.
    assert 'api_key' not in provider
    assert 'cookie' not in provider
    assert secret not in json.dumps(provider, default=str)
    assert not any(value == secret for value in provider.values())


def test_state_never_returns_an_oauth_token(monkeypatch):
    """Token OAuth também não: só o estado de conexão."""
    from ai_bridge import config

    token = 'sk-ant-oat01-PROBE-TOKEN-abcdef'
    config.save({'providers': [{'name': 'oauth-probe', 'base_url': 'https://api.example.com',
                                'protocol': 'anthropic', 'models': [],
                                'auth': {'kind': 'oauth', 'source': 'claude'}}],
                 'targets': [], 'settings': {}})
    monkeypatch.setattr('ai_bridge.oauth.resolve',
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError('nao usar')))
    rendered = json.dumps(Bridge().state(), default=str)
    assert token not in rendered


# ── Provedor a partir de sessão de CLI (sem chave) ─────────────────────────

def test_detected_sessions_never_expose_tokens(monkeypatch):
    from ai_bridge import bridge, oauth

    class FakeSource:
        name = 'codex'
        label = 'Codex / ChatGPT'
        default_base_url = 'https://exemplo/backend'
        default_protocol = 'responses'
        login_hint = 'rode codex login'

        def load(self):
            class Token:
                refresh_token = 'r'
            return Token()

    monkeypatch.setattr(oauth, 'SOURCES', {'codex': FakeSource()})
    res = bridge.Bridge().detected_sessions()
    assert res['ok'] and res['sessions'][0]['source'] == 'codex'
    assert set(res['sessions'][0]) == {'source', 'label', 'base_url', 'protocol', 'has_refresh'}


def test_provider_from_session_is_created_without_a_key(monkeypatch, tmp_path):
    from ai_bridge import bridge, config, oauth

    monkeypatch.setattr(config, 'CONFIG_FILE', tmp_path / 'config.json', raising=False)
    monkeypatch.setattr(config, 'CONFIG_DIR', tmp_path, raising=False)

    class FakeSource:
        name = 'codex'
        label = 'Codex / ChatGPT'
        default_base_url = 'https://exemplo/backend'
        default_protocol = 'responses'
        login_hint = 'rode codex login'
        default_models = ('gpt-x',)

        def load(self):
            class Token:
                refresh_token = 'r'
            return Token()

    monkeypatch.setattr(oauth, 'SOURCES', {'codex': FakeSource()})
    res = bridge.Bridge().create_provider_from_session('codex')
    assert res['ok'] is True, res
    providers = config.get_providers()
    assert providers[0]['name'] == 'codex'
    assert providers[0]['auth']['kind'] == 'oauth'
    assert providers[0]['base_url'] == 'https://exemplo/backend'


def test_provider_from_session_refuses_without_a_session(monkeypatch, tmp_path):
    from ai_bridge import bridge, config, oauth

    monkeypatch.setattr(config, 'CONFIG_FILE', tmp_path / 'config.json', raising=False)
    monkeypatch.setattr(config, 'CONFIG_DIR', tmp_path, raising=False)

    class FakeSource:
        name = 'codex'
        label = 'Codex / ChatGPT'
        default_base_url = 'https://exemplo'
        default_protocol = 'responses'
        login_hint = 'rode codex login'

        def load(self):
            return None

    monkeypatch.setattr(oauth, 'SOURCES', {'codex': FakeSource()})
    res = bridge.Bridge().create_provider_from_session('codex')
    assert res['ok'] is False and 'sessão' in res['error']
    assert config.get_providers() == []


def test_provider_from_session_uses_the_cli_model_when_api_has_none(monkeypatch, tmp_path):
    """ChatGPT nao expoe /models: usar o modelo que a CLI ja configura."""
    from ai_bridge import bridge, cli_models, config, oauth

    monkeypatch.setattr(config, 'CONFIG_FILE', tmp_path / 'config.json', raising=False)
    monkeypatch.setattr(config, 'CONFIG_DIR', tmp_path, raising=False)
    monkeypatch.setattr(cli_models, 'hint_for', lambda source: 'gpt-5.6-luna')
    # Nao depender do cache real da maquina: fixa o catalogo.
    monkeypatch.setattr(cli_models, 'models_for',
                        lambda source: [{'id': 'gpt-5.6-luna', 'label': 'gpt-5.6-luna'}])

    class FakeSource:
        name = 'codex'
        label = 'Codex / ChatGPT'
        default_base_url = 'https://chatgpt.com/backend-api/codex'
        default_protocol = 'responses'
        login_hint = 'rode codex login'

        def load(self):
            class Token:
                refresh_token = 'r'
            return Token()

    monkeypatch.setattr(oauth, 'SOURCES', {'codex': FakeSource()})
    api = bridge.Bridge()
    monkeypatch.setattr(api, 'fetch_models', lambda **kw: {'ok': False, 'error': 'sem /models'})

    res = api.create_provider_from_session('codex')
    assert res['ok'] is True
    assert res['models'] == 1
    assert res['model_source'] == 'cli-config'
    modelos = config.get_provider('codex')['models']
    assert modelos[0]['id'] == 'gpt-5.6-luna'


def test_cli_models_reads_the_codex_config(tmp_path, monkeypatch):
    from ai_bridge import cli_models

    (tmp_path / 'config.toml').write_text('model = "gpt-teste-1"' + chr(10),
                                            encoding='utf-8')
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    assert cli_models.hint_for('codex') == 'gpt-teste-1'
    assert cli_models.hint_for('desconhecido') == ''


def test_claude_models_come_from_the_installed_cli(tmp_path, monkeypatch):
    """Sem /models na API, os IDs vêm do proprio binario do Claude Code."""
    from ai_bridge import cli_models

    blob = (b'... claude-sonnet-4-5 ... claude-opus-4-20250514 ... '
            b'claude-sonnet-4-5-20250929 ... claude-fable-5-1 ... '
            b'claude-sonnet-4-20 ...')
    binary = tmp_path / 'claude.exe'
    binary.write_bytes(blob)
    monkeypatch.setenv('AI_BRIDGE_CLAUDE_CLI', str(binary))
    monkeypatch.setattr(cli_models, '_CLAUDE_CACHE', None)

    ids = [item['id'] for item in cli_models.models_for('claude')]
    assert 'claude-sonnet-4-5' in ids
    assert 'claude-opus-4-20250514' in ids
    assert 'claude-sonnet-4-5-20250929' in ids
    # codinome interno e fragmento nao entram
    assert 'claude-fable-5-1' not in ids
    assert 'claude-sonnet-4-20' not in ids


def test_models_for_unknown_source_is_empty():
    from ai_bridge import cli_models

    assert cli_models.models_for('desconhecido') == []


def test_codex_catalog_comes_from_the_cli_cache(tmp_path, monkeypatch):
    """O cache do CLI traz o catalogo real do backend (slug + display_name)."""
    from ai_bridge import cli_models

    cache = tmp_path / 'models_cache.json'
    cache.write_text(__import__('json').dumps({'models': [
        {'slug': 'gpt-x', 'display_name': 'GPT-X', 'supported_in_api': True},
        {'slug': 'interno', 'display_name': 'Interno', 'supported_in_api': False},
        {'display_name': 'sem slug'},
    ]}), encoding='utf-8')
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    catalog = cli_models.codex_catalog()
    assert [item['id'] for item in catalog] == ['gpt-x']
    assert catalog[0]['label'] == 'GPT-X'


def test_executable_count_comes_from_the_policy(monkeypatch):
    """counts.executable era constante 0; agora sai da política real."""
    from ai_bridge import bridge

    api = bridge.Bridge()
    payload = {
        'ok': True,
        'agents': [
            {'id': 'codex', 'installed': True},
            {'id': 'claude', 'installed': True},
            {'id': 'aider', 'installed': True},
            {'id': 'qoder', 'installed': False},
        ],
        'counts': {'total': 4, 'discovered': 3, 'unavailable': 1, 'executable': 0},
    }
    monkeypatch.setattr(api, 'execution_policy_status',
                        lambda: {'ok': True, 'enabled': True, 'agents': ['codex', 'claude', 'aider']})
    annotated = api._annotate_executable(payload)
    # 2026-12-01: aider passou a ter adaptador (flags observadas no --help), então ele
    # entra na lista de executáveis; qoder continua sem adaptador e nunca executa.
    assert annotated['counts']['executable'] == 3
    assert annotated['executable_agents'] == ['aider', 'claude', 'codex']
    assert {a['id']: a['executable_now'] for a in annotated['agents']}['codex'] is True
    assert {a['id']: a['executable_now'] for a in annotated['agents']}['aider'] is True
    assert {a['id']: a['executable_now'] for a in annotated['agents']}['qoder'] is False


def test_executable_count_is_zero_without_policy(monkeypatch):
    from ai_bridge import bridge

    api = bridge.Bridge()
    monkeypatch.setattr(api, 'execution_policy_status', lambda: {'ok': True, 'enabled': False})
    payload = {'ok': True, 'agents': [{'id': 'codex', 'installed': True}],
               'counts': {'total': 1, 'discovered': 1, 'unavailable': 0, 'executable': 0}}
    assert api._annotate_executable(payload)['counts']['executable'] == 0
