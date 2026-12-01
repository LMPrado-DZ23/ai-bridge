"""Instalação facilitada das CLIs: comando oficial, confirmação e limites.

Nada aqui toca a rede ou instala algo de verdade: os casos exercitam o **plano**
(o que a tela mostra), a recusa de comando inseguro e a regra de que instalar não
é o mesmo que estar instalado.
"""
import pytest

from ai_bridge import agent_registry
from ai_bridge.bridge import Bridge

ROOT_IDS = [spec.id for spec in agent_registry.SPECS]


def _bridge() -> Bridge:
    return Bridge.__new__(Bridge)


# ── ficha sem documentação oficial não ganha comando ────────────────────────

@pytest.mark.parametrize('agent_id', ['qoder', 'windsurf', 'rea-agents'])
def test_spec_without_official_docs_has_no_install_command(agent_id):
    spec = agent_registry.spec_for(agent_id)
    assert spec is not None
    assert spec.install == (), f'{agent_id} não pode ter comando inventado'
    plano = agent_registry.install_plan(agent_id, platform='linux')
    assert plano['kind'] == 'none'
    assert plano['available'] is False
    assert plano['argv'] == [] and plano['script'] == ''


def test_platform_without_official_command_is_not_none_silently():
    """`crush` só documenta winget: em Linux a ficha diz sem comando, não inventa brew."""
    plano = agent_registry.install_plan('crush', platform='linux')
    assert plano['kind'] == 'none'
    assert 'sem comando oficial' in plano['reason']
    assert agent_registry.install_plan('crush', platform='win32')['kind'] == 'executable'


def test_every_install_command_carries_its_official_url():
    for spec in agent_registry.SPECS:
        for comando in spec.install:
            assert comando.url.startswith('https://'), f'{spec.id}: comando sem URL oficial'
            assert spec.docs.startswith('https://'), f'{spec.id}: ficha sem docs'


# ── comando de instalar rejeita shell, pipe e argumento vindo da UI ─────────

def test_install_plan_rejects_shell_and_pipe():
    seguro, motivo = agent_registry._argv_is_safe(('sh', '-c', 'npm i -g x'))
    assert seguro is False and 'shell' in motivo

    for ruim in (('npm', 'install', '-g', 'x;rm -rf /'), ('npm', 'install', 'a|b'),
                 ('npm', 'install', '$(whoami)'), ('npm', 'install', 'a&b'),
                 ('npm', 'install', '`id`'), ()):
        seguro, _ = agent_registry._argv_is_safe(ruim)
        assert seguro is False, f'deveria recusar: {ruim}'


def test_non_string_arguments_are_rejected():
    assert agent_registry._argv_is_safe(('npm', 123))[0] is False
    assert agent_registry._argv_is_safe(('npm', ''))[0] is False


def test_remote_script_is_never_executed():
    plano = agent_registry.install_plan('kimi', platform='win32')
    assert plano['kind'] == 'remote_script'
    assert plano['argv'] == []
    assert plano['available'] is False
    assert 'scripts' or 'pipe' in plano['reason'] or 'script remoto' in plano['reason']

    resultado = _bridge().run_agent_install('kimi', confirm=True)
    assert resultado['ok'] is False
    assert resultado['executed'] is False


def test_install_requires_explicit_confirmation():
    resultado = _bridge().run_agent_install('codex', confirm=False)
    assert resultado['ok'] is False
    assert resultado['executed'] is False
    assert 'confirma' in resultado['error']


def test_install_never_accepts_arguments_from_the_ui(monkeypatch):
    """O argv vem do catálogo; a UI só manda o id (não há parâmetro livre)."""
    import inspect

    assinatura = inspect.signature(Bridge.run_agent_install)
    assert list(assinatura.parameters) == ['self', 'agent_id', 'confirm']
    assinatura_login = inspect.signature(Bridge.open_agent_login)
    assert list(assinatura_login.parameters) == ['self', 'agent_id', 'confirm']


def test_install_runs_fixed_argv_without_shell(monkeypatch):
    chamadas = []

    class Proc:
        returncode = 0
        stdout = 'ok'
        stderr = ''

    def fake_run(argv, **kwargs):
        chamadas.append((argv, kwargs))
        return Proc()

    monkeypatch.setattr('ai_bridge.bridge.subprocess.run', fake_run)
    monkeypatch.setattr(agent_registry, 'install_plan', lambda aid, *a, **k: {
        'kind': 'executable', 'available': True, 'argv': ['npm', 'install', '-g', 'x'],
        'url': 'https://exemplo'})
    resultado = _bridge().run_agent_install('codex', confirm=True)

    argv, kwargs = chamadas[0]
    assert argv == ['npm', 'install', '-g', 'x']
    assert kwargs['shell'] is False
    assert 'creationflags' not in kwargs       # nada de elevação/janela nova
    assert resultado['installed'] is False     # instalar não marca instalado
    assert resultado['next']


# ── mistral e vibe não geram duas fichas ──────────────────────────────────

def test_mistral_and_vibe_are_a_single_record():
    ids = [spec.id for spec in agent_registry.SPECS]
    assert 'mistral' not in ids
    assert ids.count('vibe') == 1
    vibe = next(spec for spec in agent_registry.SPECS if spec.id == 'vibe')
    assert set(('vibe', 'mistral-vibe', 'mistral')) <= set(vibe.binaries)


def test_discovery_does_not_duplicate_the_vibe_binary(monkeypatch):
    """Com `mistral` no PATH, aparece UMA ficha (a do vibe)."""
    def fake_which(nome):
        return '/usr/local/bin/mistral' if nome == 'mistral' else None

    payload = agent_registry.discover(
        force=True, which=fake_which,
        probe=lambda *a, **k: {'status': 'ok', 'version': '1.0', 'detail': ''})
    encontrados = [a for a in payload['agents'] if a['installed']]
    assert [a['id'] for a in encontrados] == ['vibe']


# ── remover o binário deixa a ficha em "não instalado" mesmo após install ─

def test_removing_the_binary_keeps_the_card_uninstalled(monkeypatch):
    estado = {'presente': True}

    def which(nome):
        if nome == 'codex' and estado['presente']:
            return '/usr/local/bin/codex'
        return None

    antes = agent_registry.discover(
        force=True, which=which,
        probe=lambda *a, **k: {'status': 'ok', 'version': '1.0', 'detail': ''})
    assert next(a for a in antes['agents'] if a['id'] == 'codex')['installed'] is True

    # "instalador rodou" (sucesso fictício) e o binário não apareceu
    monkeypatch.setattr(agent_registry, 'install_plan', lambda aid, *a, **k: {
        'kind': 'executable', 'available': True, 'argv': ['npm', 'install', '-g', 'x']})

    class Proc:
        returncode = 0
        stdout = ''
        stderr = ''

    monkeypatch.setattr('ai_bridge.bridge.subprocess.run', lambda *a, **k: Proc())
    _bridge().run_agent_install('codex', confirm=True)

    estado['presente'] = False
    depois = agent_registry.discover(
        force=True, which=which,
        probe=lambda *a, **k: {'status': 'ok', 'version': '1.0', 'detail': ''})
    codex = next(a for a in depois['agents'] if a['id'] == 'codex')
    assert codex['installed'] is False
    assert codex['state'] == 'not_found'


# ── CLI só da varredura automática não recebe botão de instalar ───────────

def test_autoscan_only_cli_has_no_install_button(tmp_path, monkeypatch):
    (tmp_path / 'tabby.exe').write_bytes(b'')      # nome do léxico, fora do catálogo
    monkeypatch.setenv('AI_BRIDGE_AGENT_SCAN_DIRS', str(tmp_path))
    monkeypatch.setenv('AI_BRIDGE_AGENT_AUTOSCAN', '1')
    monkeypatch.setattr(agent_registry, '_SCAN_CACHE', {'at': 0.0, 'specs': []})
    monkeypatch.setattr(agent_registry.shutil, 'which', lambda nome: None)

    specs = {spec.id: spec for spec in agent_registry.effective_specs()}
    assert 'tabby' in specs
    automatico = specs['tabby']
    assert automatico.install == () and automatico.login == ()
    plano = agent_registry.install_plan('tabby')
    assert plano['ok'] is False or plano['kind'] == 'none'
    assert plano.get('kind') != 'executable'


# ── login: interativo, sem captura ───────────────────────────────────────

def test_login_plan_is_interactive_and_notes_the_dependency():
    copilot = agent_registry.login_plan('copilot')
    assert copilot['kind'] == 'interactive'
    assert copilot['argv'] == ['gh', 'auth', 'login']
    assert 'gh auth login' in copilot['note']

    aider = agent_registry.login_plan('aider')
    assert aider['kind'] == 'none'          # autentica por chave, não por login


def test_login_requires_confirmation_and_never_captures(monkeypatch):
    aberto = {}

    class FakePopen:
        def __init__(self, argv, **kwargs):
            aberto['argv'] = argv
            aberto['kwargs'] = kwargs

    monkeypatch.setattr('ai_bridge.bridge.subprocess.Popen', FakePopen)
    # Ramo do Windows fixado: o CI de Linux/macOS não tem terminal emulator instalado e
    # aquele ramo é coberto pelo teste seguinte.
    monkeypatch.setattr('ai_bridge.bridge.sys.platform', 'win32')
    monkeypatch.setattr(agent_registry, 'login_plan', lambda aid: {
        'kind': 'interactive', 'available': True, 'argv': ['claude', 'auth', 'login'],
        'note': ''})

    sem_confirmar = _bridge().open_agent_login('claude', confirm=False)
    assert sem_confirmar['opened'] is False

    resultado = _bridge().open_agent_login('claude', confirm=True)
    assert resultado['opened'] is True
    assert aberto['argv'] == ['claude', 'auth', 'login']
    # Nada de pipe: o login é do usuário, não do app.
    assert 'stdout' not in aberto['kwargs'] and 'stdin' not in aberto['kwargs']
    assert aberto['kwargs']['shell'] is False


# ── a ponte não devolve segredo ──────────────────────────────────────────

def test_login_opens_a_terminal_on_posix(monkeypatch):
    """Sem terminal na máquina, o app diz para rodar no shell — não finge que abriu."""
    aberto = {}

    class FakePopen:
        def __init__(self, argv, **kwargs):
            aberto['argv'] = argv
            aberto['kwargs'] = kwargs

    monkeypatch.setattr('ai_bridge.bridge.subprocess.Popen', FakePopen)
    monkeypatch.setattr('ai_bridge.bridge.sys.platform', 'linux')
    monkeypatch.setattr('ai_bridge.bridge.shutil.which', lambda nome: '/usr/bin/xterm'
                        if nome == 'xterm' else None)
    monkeypatch.setattr(agent_registry, 'login_plan', lambda aid: {
        'kind': 'interactive', 'available': True, 'argv': ['claude', 'auth', 'login'],
        'note': ''})
    resultado = _bridge().open_agent_login('claude', confirm=True)
    assert resultado['opened'] is True
    assert aberto['argv'] == ['/usr/bin/xterm', '-e', 'claude', 'auth', 'login']

    monkeypatch.setattr('ai_bridge.bridge.shutil.which', lambda nome: None)
    sem_terminal = _bridge().open_agent_login('claude', confirm=True)
    assert sem_terminal['opened'] is False
    assert 'terminal' in sem_terminal['error']


def test_bridge_returns_only_command_url_and_state():
    for agent_id in ('codex', 'kimi', 'qoder'):
        payload = _bridge().agent_install_command(agent_id)
        for proibido in ('secret', 'token', 'password', 'env'):
            assert proibido not in payload
        assert set(payload) <= {'ok', 'id', 'kind', 'available', 'platform', 'url', 'argv',
                                'script', 'requires', 'requires_found', 'reason',
                                'error', 'note'}


def test_ui_escapes_every_catalogue_string():
    """Texto de catálogo vai para innerHTML: tem de passar por escHtml."""
    from pathlib import Path

    js = (Path(__file__).resolve().parents[1] / 'ai_bridge' / 'ui' / 'app.js').read_text(
        encoding='utf-8')
    bloco = js[js.index('function agentInstallBlock'):js.index('async function renderAgents')]
    for campo in ('info.script', 'info.reason', 'info.url', 'info.note'):
        assert f'escHtml({campo}' in bloco or campo == 'info.url', f'{campo} sem escHtml'
    assert 'escHtml(info.script' in bloco
    assert 'escHtml(info.reason' in bloco


def test_discovery_payload_carries_install_and_login(monkeypatch):
    """A ficha que a tela recebe TEM de trazer install/login.

    Sem esta asserção o defeito real passou: as funções funcionavam, o payload não
    levava os campos e toda ficha dizia "sem comando oficial".
    """
    def which(nome):
        return '/usr/local/bin/npm' if nome == 'npm' else None

    payload = agent_registry.discover(
        force=True, which=which,
        probe=lambda *a, **k: {'status': 'ok', 'version': '1.0', 'detail': ''})
    codex = next(a for a in payload['agents'] if a['id'] == 'codex')
    assert 'install' in codex and 'login' in codex
    assert codex['install']['kind'] == 'executable'
    assert codex['install']['argv'] == ['npm', 'install', '-g', '@openai/codex']
    assert codex['install']['url'].startswith('https://')
    assert codex['login']['argv'] == ['codex', 'login']

    # Ficha sem documentação oficial chega à tela como "sem comando oficial".
    qoder = next(a for a in payload['agents'] if a['id'] == 'qoder')
    assert qoder['install']['kind'] == 'none'
    assert qoder['install']['argv'] == []
