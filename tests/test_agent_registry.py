"""Contract tests for the read-only agent registry (no real CLI is executed)."""
import json
import sys
from pathlib import Path

import pytest

from ai_bridge import agent_registry, agents


AGENT_KEYS = {
    'id', 'label', 'description', 'docs', 'platforms', 'platform_supported',
    'installed', 'path', 'launch', 'version', 'version_status', 'version_detail',
    'auth', 'connected', 'tested', 'execution', 'capabilities', 'state', 'reason',
    # Instalação facilitada (2026-12-01): a ficha carrega o comando oficial de instalar
    # e o de login, com URL. Nenhum segredo — só argv, URL e estado.
    'install', 'login',
}

PAYLOAD_KEYS = {
    'ok', 'schema', 'generated_at', 'platform', 'execution_enabled',
    'counts', 'agents', 'cached',
}


def _fake_which(mapping):
    """which() that only knows the binaries in mapping."""
    return lambda name: mapping.get(name)


def _no_probe(path, args, timeout=None):
    raise AssertionError('probe must not run for this case')


@pytest.fixture(autouse=True)
def _clear_cache(monkeypatch, tmp_path):
    # O catálogo agora reconhece instalações nativas fora do PATH (incluindo
    # ~/.qoder). Isolar o HOME mantém os testes determinísticos em máquinas
    # que tenham CLIs reais instaladas.
    isolated_home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(isolated_home))
    monkeypatch.setenv('USERPROFILE', str(isolated_home))
    agent_registry.reset_cache()
    yield
    agent_registry.reset_cache()


def test_every_runner_command_has_a_discovery_spec():
    """O runner nao pode oferecer agente que a descoberta nao conhece.

    A recíproca nao vale: qoder, windsurf, amp, cline e continue sao **apenas
    descoberta** (sem adaptador de execucao testado). Inventar um adaptador para eles
    seria pior do que nao executa-los.

    Mudanca de 2026-12-01: aider e vibe deixaram de ser apenas-descoberta porque as flags
    de execucao foram **observadas** no `--help` instalado (aider `--message` e
    `--yes-always`; vibe `--prompt`/-p). Aider continua exigindo as duas flags verificadas:
    sem `--yes-always` o plano e bloqueado, porque ele perguntaria antes de editar.
    """
    known = {spec.id for spec in agent_registry.SPECS}
    assert set(agents.COMMANDS) <= known
    assert {'codex', 'claude'} <= set(agents.COMMANDS)
    only_discovery = known - set(agents.COMMANDS)
    assert 'qoder' in only_discovery


def test_payload_contract():
    payload = agent_registry.discover(which=_fake_which({}), probe=_no_probe)
    assert set(payload) == PAYLOAD_KEYS
    assert payload['schema'] == 'ai_bridge.agents/v1'
    assert payload['ok'] is True
    assert payload['platform'] == sys.platform
    assert payload['execution_enabled'] is False
    assert len(payload['agents']) == len(agent_registry.SPECS)
    for entry in payload['agents']:
        assert set(entry) == AGENT_KEYS


def test_missing_binary_is_not_found_and_explains_where_it_looked():
    """Sem binário é `not_found`; `unavailable` fica para binário que não executa."""
    payload = agent_registry.discover(which=_fake_which({}), probe=_no_probe)
    codex = next(a for a in payload['agents'] if a['id'] == 'codex')
    assert codex['state'] == 'not_found'
    assert payload['counts']['unavailable'] >= 1   # ausente conta como indisponível
    assert codex['installed'] is False
    assert codex['path'] is None
    assert 'PATH' in codex['reason']
    assert codex['version_status'] == 'not_run'


def test_installed_reports_real_version_and_stays_unverified():
    calls = []

    def probe(path, args, timeout=None):
        calls.append((path, args))
        return {'status': 'ok', 'version': 'codex-cli 9.9.9', 'detail': ''}

    payload = agent_registry.discover(
        which=_fake_which({'codex': r'C:\bin\codex.exe'}), probe=probe)
    codex = next(a for a in payload['agents'] if a['id'] == 'codex')

    assert calls == [(r'C:\bin\codex.exe', ('--version',))]
    assert codex['state'] == 'discovered'
    assert codex['installed'] is True
    assert codex['version'] == 'codex-cli 9.9.9'
    assert codex['version_status'] == 'ok'
    # Discovered is not authenticated / connected / tested.
    assert codex['auth']['status'] == 'unknown'
    assert codex['connected'] == 'not_applicable'
    assert codex['tested'] == 'not_run'
    assert codex['execution']['enabled'] is False


def test_windows_wrapper_is_rejected_instead_of_executed(tmp_path):
    shim = tmp_path / 'claude.cmd'
    shim.write_text('@ECHO off\r\necho no javascript here\r\n', encoding='utf-8')
    payload = agent_registry.discover(which=_fake_which({'claude': str(shim)}),
                                     probe=_no_probe)
    claude = next(a for a in payload['agents'] if a['id'] == 'claude')
    assert claude['state'] == 'wrapper_rejected'
    assert claude['installed'] is True            # the file exists...
    assert claude['version_status'] == 'not_run'    # ...but we refuse to run it
    assert 'shim' in claude['reason']


def test_probe_timeout_keeps_agent_discovered_with_unknown_version():
    def probe(path, args, timeout=None):
        return {'status': 'timeout', 'version': '', 'detail': 'não respondeu a --version em 6s'}

    payload = agent_registry.discover(
        which=_fake_which({'gemini': '/usr/local/bin/gemini'}), probe=probe)
    gemini = next(a for a in payload['agents'] if a['id'] == 'gemini')
    assert gemini['state'] == 'discovered'
    assert gemini['version_status'] == 'timeout'
    assert gemini['version'] is None
    assert 'não respondeu' in gemini['version_detail']


def test_probe_failure_is_reported_not_hidden():
    def probe(path, args, timeout=None):
        return {'status': 'error', 'version': '', 'detail': 'exit 1'}

    payload = agent_registry.discover(
        which=_fake_which({'opencode': '/opt/opencode'}), probe=probe)
    entry = next(a for a in payload['agents'] if a['id'] == 'opencode')
    assert entry['state'] == 'discovered'
    assert entry['version_status'] == 'error'
    assert entry['version_detail'] == 'exit 1'


def test_exit_zero_without_a_version_is_not_treated_as_success():
    """A Windows shim can answer exit 0 with 'CLI was not found'."""
    def probe(path, args, timeout=None):
        return {'status': 'unexpected', 'version': '',
                'detail': 'GitHub Copilot CLI was not found. Run copilot --help.'}

    payload = agent_registry.discover(
        which=_fake_which({'copilot': r'C:\bin\copilot.exe'}), probe=probe)
    entry = next(a for a in payload['agents'] if a['id'] == 'copilot')
    assert entry['version_status'] == 'unexpected'
    assert entry['version'] is None
    assert 'was not found' in entry['version_detail']


def test_copilot_without_wrapper_still_probes():
    def probe(path, args, timeout=None):
        return {'status': 'ok', 'version': 'copilot 1.0', 'detail': ''}

    payload = agent_registry.discover(
        which=_fake_which({'copilot': '/usr/bin/copilot'}), probe=probe)
    entry = next(a for a in payload['agents'] if a['id'] == 'copilot')
    assert entry['version_status'] == 'ok'
    assert entry['version'] == 'copilot 1.0'


def test_discovery_results_are_cached_until_forced():
    probes = []

    def probe(path, args, timeout=None):
        probes.append(path)
        return {'status': 'ok', 'version': 'v1', 'detail': ''}

    which = _fake_which({'codex': '/bin/codex'})
    first = agent_registry.discover(which=which, probe=probe)
    second = agent_registry.discover(which=which, probe=probe)
    forced = agent_registry.discover(which=which, probe=probe, force=True)

    assert len(probes) == 2          # one probe per uncached pass
    assert first['cached'] is False
    assert second['cached'] is True
    assert forced['cached'] is False


def test_unsupported_platform_is_reported_without_probing(tmp_path):
    spec = agent_registry.AgentSpec(
        id='future', label='Future', description='', binaries=('future',),
        platforms=('plan9',),
    )
    entry = agent_registry._describe(spec, which=_fake_which({'future': '/bin/future'}),
                                     probe=_no_probe)
    assert entry['state'] == 'unsupported_platform'
    assert entry['platform_supported'] is False
    assert entry['version_status'] == 'not_run'


def test_payload_never_carries_env_credentials_or_output():
    payload = agent_registry.discover(which=_fake_which({}), probe=_no_probe)
    encoded = json.dumps(payload).lower()
    for forbidden in ('token', 'secret', 'password', 'api_key', 'authorization'):
        assert forbidden not in encoded


def test_version_text_is_truncated_and_control_chars_removed():
    noisy = 'broken\x00\x07 cli ' + 'x' * 500

    def probe(path, args, timeout=None):
        return {'status': 'ok', 'version': agent_registry._clean(noisy), 'detail': ''}

    payload = agent_registry.discover(
        which=_fake_which({'codex': '/bin/codex'}), probe=probe)
    entry = next(a for a in payload['agents'] if a['id'] == 'codex')
    assert '\x00' not in entry['version']
    assert len(entry['version']) <= agent_registry.VERSION_OUTPUT_LIMIT


def test_registry_never_uses_a_shell():
    source = Path(agent_registry.__file__).read_text(encoding='utf-8')
    assert 'shell=True' not in source
    assert 'shell=False' in source


# ─── The real probe (no injection) ──────────────────────────────────────────

def test_probe_reads_a_real_version_string():
    result = agent_registry._probe_version(
        sys.executable, ('-c', 'print("tool 1.2.3")'))
    assert result == {'status': 'ok', 'version': 'tool 1.2.3', 'detail': ''}


def test_probe_flags_output_without_a_version_number():
    result = agent_registry._probe_version(
        sys.executable, ('-c', 'print("CLI was not found")'))
    assert result['status'] == 'unexpected'
    assert result['version'] == ''
    assert 'not found' in result['detail']


def test_probe_reports_a_non_zero_exit():
    result = agent_registry._probe_version(sys.executable, ('-c', 'raise SystemExit(3)'))
    assert result['status'] == 'error'
    assert 'exit 3' in result['detail']


def test_probe_reports_a_missing_executable():
    result = agent_registry._probe_version('definitely-not-a-real-cli-xyz', ('--version',))
    assert result['status'] == 'not_found'


def test_probe_times_out_without_raising():
    result = agent_registry._probe_version(
        sys.executable, ('-c', 'import time; time.sleep(5)'), timeout=0.4)
    assert result['status'] == 'timeout'
    assert 'não respondeu' in result['detail']


# ─── prompt injection / hostile output stays inert data ────────────────────

def test_hostile_version_text_is_kept_as_data_and_changes_nothing():
    hostile = '<img src=x onerror=alert(1)>"; rm -rf / #'

    def probe(path, args, timeout=None):
        return {'status': 'ok', 'version': agent_registry._clean(hostile), 'detail': ''}

    payload = agent_registry.discover(
        which=_fake_which({'codex': '/bin/codex'}), probe=probe)
    entry = next(a for a in payload['agents'] if a['id'] == 'codex')

    # The text is preserved as a plain string (evidence for the user), never
    # interpreted, and it cannot enable execution or change policy.
    assert entry['version'].startswith('<img src=x')
    assert entry['execution']['enabled'] is False
    assert entry['state'] == 'discovered'
    assert entry['auth']['status'] == 'unknown'
    assert entry['tested'] == 'not_run'


def test_hostile_reason_cannot_promote_an_agent_to_executable():
    hostile_path = '/tmp/cli; touch /tmp/pwned'

    def probe(path, args, timeout=None):
        return {'status': 'error', 'version': '', 'detail': 'exit 1'}

    payload = agent_registry.discover(
        which=_fake_which({'opencode': hostile_path}), probe=probe)
    entry = next(a for a in payload['agents'] if a['id'] == 'opencode')
    assert entry['path'] == hostile_path      # data, not a command
    assert entry['execution']['enabled'] is False
    assert payload['counts']['executable'] == 0


def test_launcher_stub_is_reported_as_present_but_unavailable():
    """`copilot --version` avisa que a CLI não existe.

    O binário existe (fica em `path`), então `installed` é True; mas o estado é
    `unavailable` para a tela não oferecer um agente que não roda, e o motivo diz
    que a CLI por trás do comando não está instalada.
    """
    from ai_bridge import agent_registry

    spec = next(s for s in agent_registry.SPECS if s.id == 'copilot')

    def fake_which(name):
        return '/usr/local/bin/copilot'

    def fake_probe(executable, args):
        return {'status': 'unexpected', 'version': '',
                'detail': 'GitHub Copilot CLI was not found. Run copilot to install it.'}

    entry = agent_registry._describe(spec, which=fake_which, probe=fake_probe)
    assert entry['state'] == 'unavailable'
    # O binário existe; o que falta é a CLI por trás dele. `installed` descreve o
    # binário, e por isso é True — antes era False e a tela dizia "não encontrado",
    # o que fazia o usuário achar que o app não procurou.
    assert entry['installed'] is True
    assert entry['path'] == '/usr/local/bin/copilot'
    assert 'not found' in entry['version_detail']
    assert 'não está instalada' in entry['reason']


def test_working_cli_stays_discovered():
    from ai_bridge import agent_registry

    spec = next(s for s in agent_registry.SPECS if s.id == 'copilot')

    entry = agent_registry._describe(
        spec, which=lambda name: '/usr/local/bin/copilot',
        probe=lambda exe, args: {'status': 'ok', 'version': '1.2.3', 'detail': ''})
    assert entry['state'] == 'discovered'
    assert entry['installed'] is True


def test_catalog_covers_the_clis_people_actually_install():
    """Aider, Qoder, Windsurf, Amp, Cline e Continue precisam estar no catálogo."""
    ids = {spec.id for spec in agent_registry.SPECS}
    for expected in ('aider', 'qoder', 'windsurf', 'amp', 'cline', 'continue', 'qwen',
                     'rea-agents'):
        assert expected in ids, expected


def test_discovery_preserves_the_catalog_order(monkeypatch):
    """Sondagem em paralelo não pode embaralhar a lista."""
    payload = agent_registry.discover(which=lambda name: None, probe=_no_probe, force=True)
    assert [a['id'] for a in payload['agents']] == [spec.id for spec in agent_registry.SPECS]


def test_version_read_is_cached_on_disk(tmp_path, monkeypatch):
    """CLI lenta (aider 7-8s) não pode ser relida a cada visita."""
    cache_file = tmp_path / 'agent-versions.json'
    monkeypatch.setenv('AI_BRIDGE_VERSION_CACHE', str(cache_file))
    calls = []

    def fake_probe(executable, args):
        calls.append(executable)
        return {'status': 'ok', 'version': '1.2.3', 'detail': ''}

    def fake_which(name):
        return '/usr/bin/codex' if name == 'codex' else None

    agent_registry.discover(which=fake_which, probe=fake_probe, force=True)
    assert cache_file.is_file()
    assert len(calls) == 1

    agent_registry._CACHE = {'at': 0.0, 'payload': None}
    agent_registry.discover(which=fake_which, probe=fake_probe)   # sem force: usa o cache
    assert len(calls) == 1, 'segunda descoberta não pode executar a CLI de novo'
    codex = next(a for a in agent_registry.discover(which=fake_which, probe=fake_probe)['agents']
                 if a['id'] == 'codex')
    assert codex['version'] == '1.2.3'


def test_autoscan_finds_a_cli_the_catalog_does_not_know(tmp_path, monkeypatch):
    """Kimi/Mistral instalados fora do catálogo precisam aparecer assim mesmo."""
    (tmp_path / 'kimi-cli.exe').write_bytes(b'')
    (tmp_path / 'playwright.cmd').write_bytes(b'')      # casaria com o lexico? nao deve entrar
    (tmp_path / 'notepad.exe').write_bytes(b'')         # sem relacao
    monkeypatch.setenv('AI_BRIDGE_AGENT_SCAN_DIRS', str(tmp_path))
    monkeypatch.setenv('AI_BRIDGE_AGENT_AUTOSCAN', '1')
    monkeypatch.setattr(agent_registry, '_SCAN_CACHE', {'at': 0.0, 'specs': []})

    specs = {spec.id: spec for spec in agent_registry.effective_specs()}
    assert 'codex' in specs                    # curados continuam
    # kimi-cli é binário curado: entra pelo caminho do spec existente
    assert 'kimi' in specs
    assert specs['kimi'].path_hint.endswith('kimi-cli.exe')
    assert 'playwright' not in specs           # auxiliar, nao agente
    assert 'notepad' not in specs


def test_autoscan_can_be_turned_off(tmp_path, monkeypatch):
    (tmp_path / 'kimi-cli.exe').write_bytes(b'')
    monkeypatch.setenv('AI_BRIDGE_AGENT_SCAN_DIRS', str(tmp_path))
    monkeypatch.setenv('AI_BRIDGE_AGENT_AUTOSCAN', '0')
    agent_registry._SCAN_CACHE = {'at': 0.0, 'specs': []}
    ids = [spec.id for spec in agent_registry.effective_specs()]
    assert ids == [spec.id for spec in agent_registry.SPECS]


def test_autoscan_ignores_helper_binaries_of_an_agent(tmp_path, monkeypatch):
    """O pacote do Codex instala auxiliares; eles não são agentes."""
    for name in ('codex-chrome-native-host.exe', 'codex-core-command-runner.exe',
                 'kimi-agent.exe'):
        (tmp_path / name).write_bytes(b'')
    monkeypatch.setenv('AI_BRIDGE_AGENT_SCAN_DIRS', str(tmp_path))
    monkeypatch.setenv('AI_BRIDGE_AGENT_AUTOSCAN', '1')
    monkeypatch.setattr(agent_registry, '_SCAN_CACHE', {'at': 0.0, 'specs': []})
    ids = [spec.id for spec in agent_registry.effective_specs()]
    assert 'kimi-agent' in ids
    assert not any('native-host' in i or 'command-runner' in i for i in ids)


def test_curated_binary_outside_path_is_found_via_scan(tmp_path, monkeypatch):
    """Kimi Code instala em ~/.kimi-code/bin: fora do PATH e invisível ao which."""
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'kimi.exe').write_bytes(b'')
    monkeypatch.setenv('AI_BRIDGE_AGENT_SCAN_DIRS', str(bin_dir))
    monkeypatch.setenv('AI_BRIDGE_AGENT_AUTOSCAN', '1')
    monkeypatch.setattr(agent_registry, '_SCAN_CACHE', {'at': 0.0, 'specs': []})
    monkeypatch.setattr(agent_registry.shutil, 'which', lambda name: None)

    specs = {spec.id: spec for spec in agent_registry.effective_specs()}
    assert specs['kimi'].path_hint.endswith('kimi.exe')


def test_describe_prefers_the_hinted_path(tmp_path):
    exe = tmp_path / 'kimi.exe'
    exe.write_bytes(b'')
    spec = agent_registry.AgentSpec(id='kimi', label='Kimi', description='',
                                    binaries=('kimi',), path_hint=str(exe))
    def probe(executable, args):
        return {'status': 'ok', 'version': '1.0', 'detail': ''}
    entry = agent_registry._describe(spec, which=lambda name: None, probe=probe)
    assert entry['installed'] is True
    assert entry['path'] == str(exe)


def test_describe_expands_user_in_hinted_path(tmp_path, monkeypatch):
    exe = tmp_path / '.qoder' / 'bin' / 'qodercli' / 'qodercli.exe'
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b'')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    spec = agent_registry.AgentSpec(id='qoder', label='Qoder', description='',
                                   binaries=('qoder',),
                                   path_hint='~/.qoder/bin/qodercli/qodercli.exe')
    entry = agent_registry._describe(
        spec,
        which=lambda name: None,
        probe=lambda executable, args: {'status': 'ok', 'version': '1.1.106', 'detail': ''},
    )
    assert entry['installed'] is True
    assert entry['path'] == str(exe)
    assert entry['version'] == '1.1.106'


def test_describe_without_hint_still_reports_not_found():
    spec = agent_registry.AgentSpec(id='x', label='X', description='', binaries=('x',))
    entry = agent_registry._describe(spec, which=lambda name: None, probe=_no_probe)
    assert entry['state'] == 'not_found'


def test_runtimes_and_editors_are_not_treated_as_agents(tmp_path, monkeypatch):
    """Ollama, LM Studio, Zed e o editor Cursor não são agentes de código."""
    for name in ('ollama.exe', 'lmstudio.exe', 'zed.exe', 'cursor.exe', 'kimi.exe'):
        (tmp_path / name).write_bytes(b'')
    monkeypatch.setenv('AI_BRIDGE_AGENT_SCAN_DIRS', str(tmp_path))
    monkeypatch.setenv('AI_BRIDGE_AGENT_AUTOSCAN', '1')
    monkeypatch.setattr(agent_registry, '_SCAN_CACHE', {'at': 0.0, 'specs': []})
    ids = [spec.id for spec in agent_registry.effective_specs()]
    assert 'kimi' in ids
    # 'cursor' existe como spec curada (Cursor CLI); o que não pode entrar é o
    # executável do editor nem runtimes de modelo.
    for noise in ('ollama', 'lmstudio', 'zed'):
        assert noise not in ids, noise
