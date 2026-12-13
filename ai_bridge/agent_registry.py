"""Agent discovery registry — read-only, no task execution.

Answers exactly one question for the desktop UI: *which coding-agent CLIs exist
on this machine, at which path, which version, and what may we honestly claim
about them?*

Design rules that keep the UI honest (see docs/engineering/COMPATIBILITY_MATRIX.md):

* ``installed`` never implies ``authenticated``, ``connected`` or ``tested``.
  Those are separate fields and stay ``unknown`` / ``not_applicable`` /
  ``not_run`` until an official probe proves otherwise.
* Discovering an agent never runs a task. The only process started here is
  ``<cli> --version`` with a timeout, bounded output, ``shell=False`` and no
  inherited stdin.
* Windows ``.cmd``/``.bat``/``.ps1`` shims are reported as ``wrapper_rejected``
  instead of being executed through ``cmd.exe`` (command-injection surface).
* Execution stays disabled by policy: this module has no code path that runs a
  prompt.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from .adapters import execution
from .adapters.capabilities import probe as _probe_help
from .adapters.contract import LaunchPlan
from .adapters.wrappers import is_shim, resolve_launch

SCHEMA = 'ai_bridge.agents/v1'

# Versão de verdade tem x.y; um dígito solto (arg0) não conta.
_VERSION_RE = re.compile(r'\d+\.\d+')

# CLIs em Python/Node levam 7-8 s quentes para responder `--version` (aider 25 s na
# primeira vez). 6 s classificava essas CLIs como "timeout" e a tela dizia "versão não
# lida" para algo instalado e funcionando.
PROBE_TIMEOUT_SECONDS = 10.0
VERSION_CACHE_TTL_SECONDS = 7 * 24 * 3600
VERSION_OUTPUT_LIMIT = 160
CACHE_TTL_SECONDS = 30.0

# Reason shown in the UI for every agent while the runner is not homologated.
EXECUTION_DISABLED_REASON = 'execução desativada nesta versão (descoberta somente)'


@dataclass(frozen=True)
class InstallCommand:
    """Comando oficial de instalação para UMA plataforma.

    ``argv`` é uma lista fixa (nunca string, nunca shell). Quando o instalador oficial é
    um script remoto (curl|bash, irm|iex), ``argv`` fica vazio e ``script`` guarda a linha
    **para copiar**: executar pipe baixado da internet não é algo que o app faça.
    """

    platform: str
    url: str = ''
    argv: tuple[str, ...] = ()
    script: str = ''

    def to_dict(self) -> dict:
        return {'platform': self.platform, 'url': self.url,
                'argv': list(self.argv), 'script': self.script}


@dataclass(frozen=True)
class AgentSpec:
    """Static description of one supported coding-agent CLI."""

    id: str
    label: str
    description: str
    binaries: tuple[str, ...]
    docs: str = ''
    version_args: tuple[str, ...] = ('--version',)
    # Candidatas: o probe só marca True se a string aparecer no --help real.
    capability_flags: tuple[str, ...] = ()
    platforms: tuple[str, ...] = ('win32', 'darwin', 'linux')
    # Caminho resolvido pela varredura: CLIs como o Kimi Code instalam em
    # ~/.kimi-code/bin/kimi.exe, fora do PATH, onde o `which` nunca as acharia.
    path_hint: str = ''
    # Instalação facilitada: só comandos copiados da documentação oficial, por sistema.
    install: tuple[InstallCommand, ...] = ()
    # Login oficial (argv fixo). Interativo sempre: o app abre, não conduz.
    login: tuple[str, ...] = ()
    login_note: str = ''

    def supports_current_platform(self) -> bool:
        return sys.platform in self.platforms


# Single source of truth for discovery. ``agents.COMMANDS`` owns argv for the
# (experimental) runner and must expose the same ids — enforced by a test.
SPECS: tuple[AgentSpec, ...] = (
    AgentSpec(
        id='codex',
        label='Codex CLI',
        description='CLI oficial do OpenAI Codex; executa tarefas de código em workspace.',
        binaries=('codex',),
        docs='https://developers.openai.com/codex/cli/',
        capability_flags=('exec', 'review', 'doctor', 'mcp', '--sandbox', '--model', '--cd'),
    ),
    AgentSpec(
        id='claude',
        label='Claude Code',
        description='CLI da Anthropic; sessões de código com ferramentas locais.',
        binaries=('claude',),
        docs='https://docs.anthropic.com/en/docs/claude-code',
        capability_flags=('-p', '--print', '--output-format', '--allowedTools', '--add-dir'),
    ),
    AgentSpec(
        id='cursor',
        label='Cursor CLI',
        description='Agente de terminal do Cursor (cursor-agent).',
        binaries=('cursor-agent', 'cursor'),
        docs='https://cursor.com/cli',
    ),
    AgentSpec(
        id='copilot',
        label='GitHub Copilot CLI',
        description='CLI do GitHub Copilot para tarefas assistidas no terminal.',
        binaries=('copilot',),
        docs='https://docs.github.com/en/copilot',
        capability_flags=('-p', '--prompt', '--model', '--output-format'),
    ),
    AgentSpec(
        id='gemini',
        label='Gemini CLI',
        description='CLI do Google Gemini para trabalho em repositório.',
        binaries=('gemini',),
        docs='https://github.com/google-gemini/gemini-cli',
    ),
    AgentSpec(
        id='opencode',
        label='OpenCode',
        description='Agente de código open source com interface de terminal.',
        binaries=('opencode',),
        docs='https://opencode.ai',
        capability_flags=('opencode run', '--model'),
    ),
    AgentSpec(
        id='aider',
        label='Aider',
        description='Par de programação no terminal; edita arquivos do repositório.',
        binaries=('aider', 'aider-chat'),
        docs='https://aider.chat',
        capability_flags=('--version', '--help', '--model', '--yes', '--yes-always',
                          '--message'),
    ),
    AgentSpec(
        id='vibe',
        label='Mistral Vibe',
        description='CLI do Mistral para tarefas no terminal, com modo não interativo.',
        binaries=('vibe', 'mistral-vibe', 'mistral'),
        docs='https://docs.mistral.ai/vibe/code/cli',
        capability_flags=('--prompt', '-p'),
    ),
    AgentSpec(
        id='qoder',
        label='Qoder',
        description='Agente de código com CLI de terminal.',
        binaries=('qoder', 'qodercli'),
        path_hint='~/.qoder/bin/qodercli/qodercli.exe',
        docs='https://qoder.com',
    ),
    AgentSpec(
        id='windsurf',
        label='Windsurf',
        description='Agente de código do Windsurf (Cascade).',
        binaries=('windsurf', 'cascade'),
        docs='https://windsurf.com',
    ),
    AgentSpec(
        id='amp',
        label='Amp',
        description='Agente de código da Sourcegraph para o terminal.',
        binaries=('amp',),
        docs='https://ampcode.com',
    ),
    AgentSpec(
        id='cline',
        label='Cline',
        description='Agente de código com CLI e extensão de editor.',
        binaries=('cline',),
        docs='https://cline.bot',
    ),
    AgentSpec(
        id='continue',
        label='Continue',
        description='Assistente de código com CLI (cn).',
        binaries=('cn', 'continue'),
        docs='https://continue.dev',
    ),
    AgentSpec(
        id='qwen',
        label='Qwen Code',
        description='CLI do Qwen Code para trabalho em repositório.',
        binaries=('qwen',),
        docs='https://github.com/QwenLM/qwen-code',
        capability_flags=('-p', '--prompt', '--model', '--output-format'),
    ),
    AgentSpec(
        id='rea-agents',
        label='REA Agents',
        description='CLI de agentes de engenharia reversa (REA).',
        binaries=('rea-agents',),
        docs='https://github.com/LMPrado-DZ23',
    ),
    AgentSpec(
        id='kimi',
        label='Kimi CLI',
        description='CLI do Kimi (Moonshot) para trabalho em repositório.',
        binaries=('kimi', 'kimi-cli', 'moonshot'),
        docs='https://kimi.moonshot.cn',
        capability_flags=('-p', '--prompt', '--model', '--output-format'),
    ),
    AgentSpec(
        id='grok',
        label='Grok CLI',
        description='CLI do Grok para agentes de código.',
        binaries=('grok',),
        docs='https://x.ai',
    ),
    AgentSpec(
        id='crush',
        label='Crush',
        description='Agente de código de terminal do Charm.',
        binaries=('crush',),
        docs='https://github.com/charmbracelet/crush',
    ),
    AgentSpec(
        id='goose',
        label='Goose',
        description='Agente de código open source da Block.',
        binaries=('goose',),
        docs='https://block.github.io/goose/',
    ),
    AgentSpec(
        id='auggie',
        label='Augment Auggie',
        description='CLI da Augment Code para trabalhar no repositório pelo terminal.',
        binaries=('auggie',),
        docs='https://docs.augmentcode.com/cli/setup-auggie/install-auggie-cli',
    ),
    AgentSpec(
        id='droid',
        label='Factory Droid',
        description='Agente de código da Factory para o terminal.',
        binaries=('droid',),
        docs='https://docs.factory.ai/droid-cli/quickstart',
    ),
    AgentSpec(
        id='plandex',
        label='Plandex',
        description='Agente de planejamento e execução de tarefas longas no terminal.',
        binaries=('plandex',),
        docs='https://docs.plandex.ai/install',
    ),
    AgentSpec(
        id='openhands',
        label='OpenHands',
        description='CLI do OpenHands para agentes de desenvolvimento no terminal.',
        binaries=('openhands',),
        docs='https://docs.openhands.dev/openhands/usage/cli/installation',
    ),
    AgentSpec(
        id='cody',
        label='Sourcegraph Cody',
        description='CLI do Cody para consultas e edições assistidas.',
        binaries=('cody',),
        docs='https://sourcegraph.com/docs/cody/clients/install-cli',
    ),
    AgentSpec(
        id='qodo',
        label='Qodo',
        description='Agentic Toolbox do Qodo para revisão e testes.',
        binaries=('qodo',),
        docs='https://www.qodo.ai/products/agentic-toolbox/',
    ),
    AgentSpec(
        id='devin',
        label='Devin CLI',
        description='Devin local no terminal, com transferência para a nuvem.',
        binaries=('devin',),
        docs='https://cognition.com/blog/devin-for-terminal',
    ),
)


# ── Descoberta automática ────────────────────────────────────────────────────
# Catálogo fixo nunca acompanha o ecossistema: em 2026-11-30 havia oito CLIs
# instaladas e o app conhecia seis. As curadas acima dão rótulo e documentação;
# o que estiver instalado e não estiver nelas vira entrada automática, para o app
# não esconder o que existe na máquina.

AUTOSCAN_ENV = 'AI_BRIDGE_AGENT_AUTOSCAN'
AUTOSCAN_DIRS_ENV = 'AI_BRIDGE_AGENT_SCAN_DIRS'
AUTOSCAN_TTL_SECONDS = 3600.0
AUTOSCAN_MAX = 20
_AGENT_HINTS = re.compile(
    r'(?:^|[-_.])(agent|aider|cline|roo|kilo|bolt|devin|goose|crush|plandex|smol|'
    r'chatgpt|tongyi|qwen|kimi|moonshot|deepseek|mistral|vibe|tabby|cody|'
    r'continue|gemini|copilot|opencode|amp|qoder|windsurf|zed|grok|codex|claude|'
    r'cursor|gpt)(?:$|[-_.])', re.IGNORECASE)
# Programas que casam com o léxico mas não são agentes de código.
_NON_AGENT = {
    'playwright', 'playwright-mcp', 'desktop-commander', 'add-skill', 'remove',
    'setup', 'skills', 'boardui', 'rea', 'npm', 'npx', 'node', 'python', 'git',
    'code', 'cursor-setup', 'agent-browser', 'chatgpt-desktop', 'llm',
    # Runtimes de modelo e editores NÃO são agentes de código: rodá-los como se
    # fossem daria "agente" com saída incompreensível.
    'ollama', 'lmstudio', 'lm-studio', 'jan', 'gpt4all', 'llamacpp', 'llama-server',
    'cursor', 'zed', 'vscode', 'code-insiders',
}
# Auxiliares que acompanham um agente e não são agentes: o pacote do Codex instala
# `codex-chrome-native-host` e `codex-core-command-runner`, que a varredura pegava
# como se fossem CLIs próprias.
_HELPER_HINTS = re.compile(
    r'(?:^|[-_])(host|runner|service|daemon|helper|sandbox|setup|install|update|'
    r'native|chrome|mcp|proxy|server|worker|plugin)(?:$|[-_])', re.IGNORECASE)
_EXTENSIONS = {'.exe', '.cmd', '.bat', '.ps1', ''}
_SCAN_CACHE: dict = {'at': 0.0, 'specs': []}


def autoscan_enabled() -> bool:
    value = os.environ.get(AUTOSCAN_ENV, '1').strip().lower()
    return value not in ('0', 'off', 'false', 'no')


def scan_directories() -> list[Path]:
    """Diretórios onde CLIs de agente costumam ser instaladas."""
    override = os.environ.get(AUTOSCAN_DIRS_ENV)
    if override:
        return [Path(part) for part in override.split(os.pathsep) if part.strip()]
    home = Path(os.path.expanduser('~'))
    candidates = [
        Path(os.environ.get('APPDATA') or home / 'AppData/Roaming') / 'npm',
        Path(os.environ.get('LOCALAPPDATA') or home / 'AppData/Local') / 'pnpm',
        Path(os.environ.get('LOCALAPPDATA') or home / 'AppData/Local') / 'Programs',
        Path(os.environ.get('LOCALAPPDATA') or home / 'AppData/Local') / 'Microsoft' / 'WindowsApps',
        home / '.local' / 'bin',
        home / '.cargo' / 'bin',
        home / '.bun' / 'bin',
        home / '.deno' / 'bin',
    ]
    # CLIs que se instalam em diretório próprio, fora do PATH (~/.kimi-code/bin,
    # ~/.qwen/bin, ~/.vibe/bin...). Só diretórios cujo nome sugere agente.
    try:
        for child in home.iterdir():
            if not child.is_dir() or not child.name.startswith('.'):
                continue
            if not _AGENT_HINTS.search(child.name.lstrip('.')):
                continue
            bin_dir = child / 'bin'
            if bin_dir.is_dir():
                candidates.append(bin_dir)
    except OSError:
        pass
    return [path for path in candidates if path.is_dir()]


def scan_agent_binaries(dirs=None, known_names=()) -> list[tuple[str, Path]]:
    """Executáveis cujo nome sugere agente de código, sem repetir o catálogo."""
    skip = {name.lower() for name in known_names} | _NON_AGENT
    found: dict[str, Path] = {}
    for directory in (dirs if dirs is not None else scan_directories()):
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if not entry.is_file():
                    continue
            except OSError:
                continue
            if entry.suffix.lower() not in _EXTENSIONS:
                continue
            stem = entry.stem.lower()
            if not stem or stem in skip or stem in found:
                continue
            if not _AGENT_HINTS.search(stem):
                continue
            if _HELPER_HINTS.search(stem):
                continue
            found[stem] = entry
    return sorted(found.items())[:AUTOSCAN_MAX]


def auto_specs(dirs=None, known_names=()) -> list:
    """AgentSpec para binário detectado que o catálogo curado não alcançaria.

    Um binário curado só é pulado se o `which` realmente o encontra; se estiver
    instalado num diretório fora do PATH, ele entra por aqui — senão o app diria
    "não instalado" para algo que está no disco.
    """
    ids = {(spec.id or '').lower() for spec in SPECS}
    curated_binaries = {name.lower() for spec in SPECS for name in spec.binaries}
    # Só os ids ficam de fora da varredura: nomes curados precisam chegar até a
    # checagem do `which` abaixo, senão um binário fora do PATH some.
    known = set(known_names) | ids if known_names else ids
    found = []
    for stem, _path in scan_agent_binaries(dirs=dirs, known_names=known):
        if stem in curated_binaries and shutil.which(stem):
            continue          # o catálogo curado já resolve este nome
        found.append(AgentSpec(id=stem, label=stem,
                               description='Detectado automaticamente nesta máquina.',
                               binaries=(stem,), docs=''))
    return found


def effective_specs(dirs=None) -> tuple:
    """Catálogo curado + o que a varredura automática achou (com cache curto)."""
    if not autoscan_enabled():
        return tuple(SPECS)
    now = time.time()
    if (now - _SCAN_CACHE['at']) < AUTOSCAN_TTL_SECONDS and _SCAN_CACHE['specs']:
        return _merge(_SCAN_CACHE.get('curated') or [], _SCAN_CACHE['specs'])

    curated: list = []
    extra: list = []
    seen: set[str] = set()
    for stem, path in scan_agent_binaries(dirs=dirs):
        owner = next((spec for spec in SPECS
                      if spec.id.lower() == stem
                      or stem in {name.lower() for name in spec.binaries}), None)
        if owner is not None:
            # Só vale como hint quando o PATH não resolve: fora do PATH nada acha.
            if shutil.which(stem) is None:
                curated.append(replace(owner, path_hint=str(path)))
            continue
        if stem in seen:
            continue
        seen.add(stem)
        extra.append(AgentSpec(id=stem, label=stem,
                               description='Detectado automaticamente nesta máquina.',
                               binaries=(stem,), docs='', path_hint=str(path)))
    _SCAN_CACHE['at'] = now
    _SCAN_CACHE['specs'] = extra
    _SCAN_CACHE['curated'] = curated
    return _merge(curated, extra)


def _merge(curated: list, extra: list) -> tuple:
    """Curados no lugar, automáticos no fim (ordem estável para a tela)."""
    merged = {spec.id: spec for spec in SPECS}
    for spec in curated:
        merged[spec.id] = spec
    return tuple(merged.values()) + tuple(extra)


# Discovery results are cached briefly: the UI re-renders on every navigation.
_LOCK = threading.Lock()
_CACHE: dict = {'at': 0.0, 'payload': None}
# Capacidades custam um `--help` por chamada; a prévia da UI repete muito.
CAPABILITIES_TTL_SECONDS = 60.0
_CAPABILITIES: dict = {}




def _version_cache_path() -> Path:
    override = os.environ.get('AI_BRIDGE_VERSION_CACHE')
    if override:
        return Path(override)
    return Path(os.path.expanduser('~')) / '.ai-bridge' / 'agent-versions.json'


def _load_version_cache() -> dict:
    try:
        data = json.loads(_version_cache_path().read_text('utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_version_cache(cache: dict) -> None:
    path = _version_cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, indent=2), encoding='utf-8')
    except OSError:
        pass


def _clean(text: str, limit: int = VERSION_OUTPUT_LIMIT) -> str:
    """Collapse whitespace, drop control chars and truncate for safe display."""
    stripped = ' '.join(str(text or '').split())
    cleaned = ''.join(ch for ch in stripped if ch >= ' ' or ch == '\t')
    return cleaned[:limit]


def _run_capture(argv, timeout: float) -> dict:
    """Run a command with bounded output and no shell. Never raises."""
    creation_flags = 0
    if sys.platform == 'win32':
        creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        completed = subprocess.run(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors='replace',
            timeout=timeout,
            shell=False,
            creationflags=creation_flags,
        )
    except subprocess.TimeoutExpired:
        return {'status': 'timeout', 'output': '', 'returncode': None}
    except FileNotFoundError:
        return {'status': 'not_found', 'output': '', 'returncode': None}
    except OSError:
        return {'status': 'error', 'output': '', 'returncode': None}
    return {'status': 'ok' if completed.returncode == 0 else 'error',
            'output': completed.stdout or '', 'returncode': completed.returncode}


def _probe_version(executable: str, args: tuple[str, ...],
                   timeout: float = PROBE_TIMEOUT_SECONDS) -> dict:
    """Run ``<cli> --version`` once. Never raises; reports a typed status."""
    result = _run_capture((executable, *args), timeout)
    status = result['status']
    if status == 'timeout':
        return {'status': 'timeout', 'version': '',
                'detail': f'não respondeu a {args[0]} em {timeout:g}s'}
    if status == 'not_found':
        return {'status': 'not_found', 'version': '', 'detail': 'executável desapareceu'}
    output = result['output']

    first_line = next((line for line in output.splitlines() if line.strip()), '')
    version = _clean(first_line)
    if result['returncode'] not in (0, None):
        return {'status': 'error', 'version': version,
                'detail': f'exit {result["returncode"]}'}
    if not _VERSION_RE.search(version):
        # Muitas CLIs imprimem avisos antes da versão; procura x.y nas demais
        # linhas. Um dígito solto ("arg0") não é versão.
        for line in output.splitlines():
            candidate = _clean(line)
            if _VERSION_RE.search(candidate):
                return {'status': 'ok', 'version': candidate, 'detail': ''}
        # Exit 0 sem número de versão é mensagem ("CLI was not found").
        return {'status': 'unexpected', 'version': '',
                'detail': version or 'sem saída'}
    return {'status': 'ok', 'version': version, 'detail': ''}


def what_platform() -> str:
    return sys.platform


def _blank_entry(spec: AgentSpec, which=shutil.which) -> dict:
    return {
        'id': spec.id,
        'label': spec.label,
        'description': spec.description,
        'docs': spec.docs,
        'platforms': list(spec.platforms),
        'platform_supported': spec.supports_current_platform(),
        'installed': False,
        'path': None,
        'launch': None,
        'version': None,
        'version_status': 'not_run',
        'version_detail': '',
        # The four states the Product spec forbids conflating:
        'auth': {'status': 'unknown', 'probe': 'no_official_command'},
        'connected': 'not_applicable',   # an agent CLI is not a routed target
        'tested': 'not_run',
        'execution': {'enabled': False, 'reason': EXECUTION_DISABLED_REASON},
        'capabilities': {
            'discover': True,
            'review': 'unverified',
            'delegate': 'unverified',
        },
        # Instalação facilitada: só comando oficial, URL e estado.
        'install': install_plan(spec.id, what_platform(), which=which),
        'login': login_plan(spec.id, which=which),
        'state': 'unavailable',
        'reason': '',
    }


def _describe(spec: AgentSpec, *, which=shutil.which, probe=_probe_version,
              force: bool = False) -> dict:
    entry = _blank_entry(spec, which=which)

    if not spec.supports_current_platform():
        entry['state'] = 'unsupported_platform'
        entry['reason'] = f'sem suporte declarado para {sys.platform}'
        return entry

    path = None
    # Caminho já resolvido pela varredura tem precedência: Kimi Code instala em
    # ~/.kimi-code/bin, fora do PATH.
    hinted = getattr(spec, 'path_hint', '') or ''
    hinted_path = Path(hinted).expanduser() if hinted else None
    if hinted_path and hinted_path.is_file():
        path = str(hinted_path)
    if path is None:
        for binary in spec.binaries:
            found = which(binary)
            if found:
                path = found
                break

    if not path:
        # Distinto de "existe mas não roda": aqui o binário realmente não está no PATH.
        entry['state'] = 'not_found'
        entry['reason'] = 'não encontrado no PATH (' + ', '.join(spec.binaries) + ')'
        return entry

    entry['path'] = path
    entry['installed'] = True

    executable = path
    launch_args: tuple[str, ...] = ()
    if is_shim(path):
        # A shim is parsed, never executed: launch `<node> <script>` directly.
        resolution = resolve_launch(path, which=which)
        if not resolution.launchable:
            entry['state'] = 'wrapper_rejected'
            entry['reason'] = resolution.reason
            entry['version_status'] = 'not_run'
            return entry
        plan = resolution.plan
        executable = plan.executable
        launch_args = plan.extra_args
        entry['launch'] = {'executable': plan.executable, 'via': plan.via,
                           'script': plan.script, 'warnings': list(plan.warnings)}
    else:
        entry['launch'] = {'executable': path, 'via': 'native',
                           'script': '', 'warnings': []}

    entry['state'] = 'discovered'

    # Versão já lida e ainda válida: evita gastar 7-8 s (ou 25 s) a cada visita.
    cached = None if force else _load_version_cache().get(f'{spec.id}|{path}')
    if cached and (time.time() - float(cached.get('at', 0))) < VERSION_CACHE_TTL_SECONDS:
        entry['version'] = cached.get('version') or None
        entry['version_status'] = 'ok' if entry['version'] else 'not_run'
        entry['version_detail'] = 'do cache local'
        return entry

    result = probe(executable, (*launch_args, *spec.version_args))
    entry['version_status'] = result['status']
    entry['version'] = result['version'] or None
    entry['version_detail'] = result['detail']
    if result['status'] == 'ok' and result['version']:
        cache = _load_version_cache()
        cache[f'{spec.id}|{path}'] = {'version': result['version'], 'at': time.time()}
        _save_version_cache(cache)

    if result['status'] == 'unexpected' or (
            result['status'] == 'error'
            and str(result.get('detail', '')).endswith('127')):
        # O comando existe mas não executa: launcher avisando que a CLI não está
        # instalada (caso real do `copilot`, que sai com 127 e escreve em stderr).
        # Dizer "discovered" faria a tela oferecer um agente que não roda.
        # O binário EXISTE (fica em `path`): o que falta é a CLI por trás dele. Dizer
        # "não encontrado" aqui fazia o usuário achar que o app não procurou direito.
        entry['installed'] = True
        entry['state'] = 'unavailable'
        entry['version'] = None
        entry['version_detail'] = result['detail'] or 'o comando existe, mas não executa'
        entry['reason'] = ('o comando existe em ' + str(path) +
                           ', mas não executa (a CLI por trás dele não está instalada)')
    return entry



def spec_for(agent_id: str) -> AgentSpec | None:
    return next((spec for spec in SPECS if spec.id == agent_id), None)


def install_plan(agent_id: str, platform: str | None = None,
                 which=shutil.which) -> dict:
    """Comando oficial de instalação para a plataforma atual — sem executar nada.

    Regras que a UI depende:

    * sem página oficial, o campo fica vazio (`kind='none'`) e a ficha mostra
      "sem comando oficial" — nada é inventado;
    * script remoto (`curl … | bash`, `irm … | iex`) vira `kind='remote_script'` com o
      texto para **copiar**; nunca é executado por nós;
    * só é executável (`available=True`) quando o argv é fixo e o programa existe no PATH.
    """
    plataforma = platform or sys.platform
    spec = spec_for(agent_id)
    if spec is None:
        return {'ok': False, 'id': agent_id, 'kind': 'unknown', 'available': False,
                'argv': [], 'script': '', 'url': '',
                'error': f'agente desconhecido: {agent_id}'}
    comando = next((item for item in spec.install if item.platform == plataforma), None)
    if comando is None:
        return {'ok': True, 'id': agent_id, 'kind': 'none', 'available': False,
                'platform': plataforma, 'url': spec.docs or '', 'argv': [], 'script': '',
                'reason': 'sem comando oficial para ' + plataforma}
    if comando.script and not comando.argv:
        return {'ok': True, 'id': agent_id, 'kind': 'remote_script', 'available': False,
                'platform': plataforma, 'url': comando.url or spec.docs,
                'script': comando.script, 'argv': [],
                'reason': 'instalador oficial é script remoto: copie e execute no seu terminal'}
    seguro, motivo = _argv_is_safe(comando.argv)
    if not seguro:
        return {'ok': True, 'id': agent_id, 'kind': 'refused', 'available': False,
                'platform': plataforma, 'url': comando.url or spec.docs,
                'argv': list(comando.argv), 'reason': motivo}
    presente = which(comando.argv[0])
    return {'ok': True, 'id': agent_id, 'kind': 'executable',
            'available': bool(presente), 'platform': plataforma,
            'url': comando.url or spec.docs, 'argv': list(comando.argv),
            'requires': comando.argv[0], 'requires_found': bool(presente),
            'reason': '' if presente else f'{comando.argv[0]} não está no PATH'}


def login_plan(agent_id: str, which=shutil.which) -> dict:
    """Comando oficial de login. Interativo: abrimos a CLI, não conduzimos o login."""
    spec = spec_for(agent_id)
    if spec is None:
        return {'ok': False, 'id': agent_id, 'kind': 'unknown', 'available': False,
                'argv': [], 'script': '', 'url': '',
                'error': f'agente desconhecido: {agent_id}'}
    if not spec.login:
        return {'ok': True, 'id': agent_id, 'kind': 'none', 'available': False,
                'argv': [], 'note': spec.login_note or 'esta CLI não tem login próprio',
                'url': spec.docs or ''}
    seguro, motivo = _argv_is_safe(spec.login)
    if not seguro:
        return {'ok': True, 'id': agent_id, 'kind': 'refused', 'available': False,
                'argv': list(spec.login), 'note': motivo}
    presente = which(spec.login[0])
    return {'ok': True, 'id': agent_id, 'kind': 'interactive',
            'available': bool(presente), 'argv': list(spec.login),
            'note': spec.login_note, 'url': spec.docs or '',
            'requires': spec.login[0], 'requires_found': bool(presente),
            'reason': '' if presente else f'{spec.login[0]} não está no PATH'}


def discover(*, force: bool = False, which=shutil.which,
             probe=_probe_version) -> dict:
    """Return the discovery payload. Never raises for a single broken CLI."""
    now = time.time()
    with _LOCK:
        cached = _CACHE['payload']
        if not force and cached and (now - _CACHE['at']) < CACHE_TTL_SECONDS:
            return {**cached, 'cached': True}

    # Sondar 12 CLIs em sequência custava 27 s (aider e gemini respondem em 7-8 s).
    # Em paralelo o tempo cai para o da CLI mais lenta, e a ordem é preservada.
    specs = effective_specs()
    # ``which`` is injectable for deterministic callers/tests. In that mode,
    # do not leak real user-level hints (for example ~/.qoder) into the fake
    # PATH being modeled; the production default still uses native hints.
    if which is not shutil.which:
        specs = [replace(spec, path_hint='') for spec in specs]

    def describe(spec):
        return _describe(spec, which=which, probe=probe, force=force)

    if len(specs) > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=min(8, len(specs)),
                                thread_name_prefix='ai-bridge-probe') as pool:
            agents = list(pool.map(
                describe,
                specs))
    else:
        agents = [describe(spec) for spec in specs]
    counts = {
        'total': len(agents),
        'discovered': sum(1 for a in agents if a['state'] == 'discovered'),
        # "Indisponíveis" inclui quem nem foi encontrado: a tela tem que mostrar que
        # existe agente ausente, não sumir com ele da contagem.
        'unavailable': sum(1 for a in agents
                           if a['state'] in ('unavailable', 'not_found')),
        'executable': 0,  # always 0: execution is gated off in this version
    }
    payload = {
        'ok': True,
        'schema': SCHEMA,
        'generated_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
        'platform': sys.platform,
        'execution_enabled': False,
        'counts': counts,
        'agents': agents,
        'cached': False,
    }

    with _LOCK:
        _CACHE['at'] = now
        _CACHE['payload'] = payload
    return payload


def reset_cache() -> None:
    """Drop the cached payloads (tests and explicit UI refresh)."""
    with _LOCK:
        _CACHE['at'] = 0.0
        _CACHE['payload'] = None
        _CAPABILITIES.clear()

def launch_plan(agent_id: str, *, force: bool = True, which=shutil.which):
    """LaunchPlan do agente descoberto, ou None se não for lançável."""
    payload = discover(force=force, which=which, probe=_probe_version)
    entry = next((item for item in payload['agents'] if item['id'] == agent_id), None)
    launch = (entry or {}).get('launch') or {}
    if not entry or entry['state'] != 'discovered' or not launch.get('executable'):
        return None
    return LaunchPlan(
        executable=launch['executable'],
        extra_args=((launch.get('script') or ''),) if launch.get('via') == 'node-shim' else (),
        via=launch.get('via', 'native'),
        script=launch.get('script') or '',
    )


def probe_capabilities(agent_id: str, *, force: bool = True,
                       which=shutil.which, run=_run_capture) -> dict:
    """Verifica o que a CLI instalada oferece, lendo o `--help` real.

    Nunca habilita execução e nunca transforma declaração em capacidade: as
    flags voltam `True` só quando aparecem no help da versão instalada.

    Com `force=False`, reaproveita o resultado por `CAPABILITIES_TTL_SECONDS`
    para a prévia da UI não disparar um `--help` a cada clique.
    """
    spec = next((item for item in SPECS if item.id == agent_id), None)
    if spec is None:
        return {'ok': False, 'error': f'agente desconhecido: {agent_id}'}

    now = time.time()
    cached = _CAPABILITIES.get(agent_id)
    if not force and cached and (now - cached['at']) < CAPABILITIES_TTL_SECONDS:
        return {**cached['payload'], 'cached': True}

    entry = next((item for item in discover(force=force, which=which, probe=_probe_version)['agents']
                  if item['id'] == agent_id), None)
    if entry is None:  # pragma: no cover - defensivo
        return {'ok': False, 'error': f'agente ausente do payload: {agent_id}'}

    launch = entry.get('launch') or {}
    plan = launch_plan(agent_id, force=force, which=which)

    payload = _probe_help(plan, spec.capability_flags, run=run)
    # Modos só aparecem como disponíveis se as flags exigidas foram observadas.
    modes = {}
    for mode, rules in execution.ADAPTERS.get(agent_id, {}).items():
        modes[mode] = all(payload['flags'].get(flag) is True for flag in rules['required'])
    payload['modes'] = modes
    payload['agent'] = agent_id
    payload['state'] = entry['state']
    payload['via'] = launch.get('via')
    payload['version'] = entry.get('version')
    payload['cached'] = False
    with _LOCK:
        _CAPABILITIES[agent_id] = {'at': time.time(), 'payload': payload}
    return payload

# ── Instalação e login oficiais ──────────────────────────────────────────────
# Cada comando abaixo foi copiado da documentação oficial (URL em `docs`) em
# 2026-12-01. Regra: sem página oficial, o campo fica VAZIO e a ficha mostra
# "sem comando oficial" — nada de `npm i -g`, `irm`, `curl` ou `brew` inventado.
#
# `install` aceita por chave a plataforma; quando o instalador oficial é script remoto
# (`curl … | bash`, `irm … | iex`) guardamos o texto em `script` e NÃO executamos o pipe.
OFICIAL: dict[str, dict] = {
    'codex': {
        'docs': 'https://learn.chatgpt.com/docs/codex/cli',
        'install': {
            'win32': ('npm install -g @openai/codex',),
            'darwin': ('npm install -g @openai/codex',),
            'linux': ('npm install -g @openai/codex',),
        },
        'login': ('codex', 'login'),
    },
    'claude': {
        'docs': 'https://code.claude.com/docs/en/setup',
        'install': {
            'win32': ('npm install -g @anthropic-ai/claude-code',),
            'darwin': ('npm install -g @anthropic-ai/claude-code',),
            'linux': ('npm install -g @anthropic-ai/claude-code',),
        },
        'login': ('claude', 'auth', 'login'),
    },
    'cursor': {
        'docs': 'https://cursor.com/docs/cli',
        # macOS/Linux: instalador oficial via curl|bash → só para copiar.
        'install': {
            'darwin': ('curl https://cursor.com/install -fsSL | bash',),
            'linux': ('curl https://cursor.com/install -fsSL | bash',),
        },
        'login': ('cursor-agent', 'login'),
    },
    'copilot': {
        'docs': 'https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli',
        'install': {
            'win32': ('npm install -g @github/copilot',),
            'darwin': ('npm install -g @github/copilot',),
            'linux': ('npm install -g @github/copilot',),
        },
        'login': ('gh', 'auth', 'login'),
        'login_note': 'O Copilot CLI usa a sessão do GitHub: autentique com `gh auth login`.',
    },
    'gemini': {
        'docs': 'https://geminicli.com/docs/get-started/authentication/',
        'install': {
            'win32': ('npm install -g @google/gemini-cli',),
            'darwin': ('npm install -g @google/gemini-cli',),
            'linux': ('npm install -g @google/gemini-cli',),
        },
        'login': ('gemini',),
        'login_note': 'O login Google acontece no primeiro uso da CLI, no navegador.',
    },
    'opencode': {
        'docs': 'https://opencode.ai/docs',
        'install': {
            'win32': ('npm install -g @opencode/cli',),
            'darwin': ('curl -fsSL https://opencode.ai/install | bash',),
            'linux': ('curl -fsSL https://opencode.ai/install | bash',),
        },
        'login': ('opencode', 'auth', 'login'),
    },
    'aider': {
        'docs': 'https://aider.chat/docs/install.html',
        'install': {
            'win32': ('python', '-m', 'pip', 'install', 'aider-install'),
            'darwin': ('python3', '-m', 'pip', 'install', 'aider-install'),
            'linux': ('python3', '-m', 'pip', 'install', 'aider-install'),
        },
        # Aider autentica por variável de ambiente/chave de provedor: não há login próprio.
    },
    'vibe': {
        'docs': 'https://docs.mistral.ai/vibe/code/cli',
        'install': {
            'darwin': ('curl -LsSf https://mistral.ai/vibe/install.sh | bash',),
            'linux': ('curl -LsSf https://mistral.ai/vibe/install.sh | bash',),
        },
        'login': ('vibe',),
        'login_note': 'O Vibe abre o fluxo de acesso no primeiro uso.',
    },
    'amp': {
        'docs': 'https://ampcode.com/docs/markdown/cli',
        'install': {
            'darwin': ('curl -fsSL https://ampcode.com/install.sh | bash',),
            'linux': ('curl -fsSL https://ampcode.com/install.sh | bash',),
        },
        'login': ('amp', 'login'),
    },
    'cline': {
        'docs': 'https://docs.cline.bot/cline-cli/installation',
        'install': {
            'win32': ('npm', 'install', '-g', 'cline'),
            'darwin': ('npm', 'install', '-g', 'cline'),
            'linux': ('npm', 'install', '-g', 'cline'),
        },
        'login': ('cline', 'auth'),
    },
    'continue': {
        'docs': 'https://docs.continue.dev/guides/cli',
        'install': {
            'win32': ('npm', 'install', '-g', '@continuedev/cli'),
            'darwin': ('npm', 'install', '-g', '@continuedev/cli'),
            'linux': ('npm', 'install', '-g', '@continuedev/cli'),
        },
        'login': ('cn', 'login'),
    },
    'qwen': {
        'docs': 'https://qwenlm.github.io/qwen-code-docs/en/users/quickstart/',
        'install': {
            'win32': ('npm', 'install', '-g', '@qwen-code/qwen-code@latest'),
            'darwin': ('npm', 'install', '-g', '@qwen-code/qwen-code@latest'),
            'linux': ('npm', 'install', '-g', '@qwen-code/qwen-code@latest'),
        },
        'login': ('qwen',),
        'login_note': 'O Qwen Code autentica no primeiro uso (OAuth ou chave).',
    },
    'kimi': {
        'docs': 'https://www.kimi.ai/academy/kimi-code-cheat-sheet',
        'install': {
            'win32': ('irm https://code.kimi.com/kimi-code/install.ps1 | iex',),
            'darwin': ('curl -fsSL https://code.kimi.com/kimi-code/install.sh | bash',),
            'linux': ('curl -fsSL https://code.kimi.com/kimi-code/install.sh | bash',),
        },
        'login': ('kimi',),
        'login_note': 'O Kimi Code autentica no primeiro uso.',
    },
    'grok': {
        'docs': 'https://docs.x.ai/build/overview',
        'install': {
            'win32': ('irm https://x.ai/cli/install.ps1 | iex',),
            'darwin': ('curl -fsSL https://x.ai/cli/install.sh | bash',),
            'linux': ('curl -fsSL https://x.ai/cli/install.sh | bash',),
        },
    },
    'crush': {
        'docs': 'https://github.com/charmbracelet/crush',
        'install': {
            'win32': ('winget', 'install', 'charmbracelet.crush'),
        },
    },
    'goose': {
        'docs': 'https://goose-docs.ai/docs/getting-started/installation',
        'install': {
            'darwin': ('brew', 'install', 'block-goose-cli'),
            'linux': ('brew', 'install', 'block-goose-cli'),
        },
    },
    # ── Novas CLIs com documentação oficial de instalação ───────────────────
    'auggie': {
        'docs': 'https://docs.augmentcode.com/cli/setup-auggie/install-auggie-cli',
        'install': {
            'win32': ('npm', 'install', '-g', '@augmentcode/auggie'),
            'darwin': ('npm', 'install', '-g', '@augmentcode/auggie'),
            'linux': ('npm', 'install', '-g', '@augmentcode/auggie'),
        },
    },
    'droid': {
        'docs': 'https://docs.factory.ai/droid-cli/quickstart',
        'install': {
            'win32': ('irm https://app.factory.ai/cli/windows | iex',),
            'darwin': ('curl -fsSL https://app.factory.ai/cli | sh',),
            'linux': ('curl -fsSL https://app.factory.ai/cli | sh',),
        },
    },
    'plandex': {
        'docs': 'https://docs.plandex.ai/install',
        'install': {
            'darwin': ('curl -sL https://plandex.ai/install.sh | bash',),
            'linux': ('curl -sL https://plandex.ai/install.sh | bash',),
        },
    },
    'openhands': {
        'docs': 'https://docs.openhands.dev/openhands/usage/cli/installation',
        'install': {
            'win32': ('python', '-m', 'pip', 'install', 'openhands-ai'),
            'darwin': ('python3', '-m', 'pip', 'install', 'openhands-ai'),
            'linux': ('python3', '-m', 'pip', 'install', 'openhands-ai'),
        },
    },
    'cody': {
        'docs': 'https://sourcegraph.com/docs/cody/clients/install-cli',
        'install': {
            'win32': ('npm', 'install', '-g', '@sourcegraph/cody'),
            'darwin': ('npm', 'install', '-g', '@sourcegraph/cody'),
            'linux': ('npm', 'install', '-g', '@sourcegraph/cody'),
        },
    },
    'qodo': {
        'docs': 'https://www.qodo.ai/products/agentic-toolbox/',
        'install': {
            'win32': ('powershell', '-ExecutionPolicy', 'Bypass', '-Command',
                      'irm https://get.qodo.ai/install.ps1 | iex'),
            'darwin': ('curl -fsSL https://get.qodo.ai | sh',),
            'linux': ('curl -fsSL https://get.qodo.ai | sh',),
        },
        'login': ('qodo', 'login'),
    },
    'devin': {
        'docs': 'https://cognition.com/blog/devin-for-terminal',
        'install': {
            'darwin': ('curl -fsSL https://cli.devin.ai/install.sh | bash',),
            'linux': ('curl -fsSL https://cli.devin.ai/install.sh | bash',),
        },
    },
}

# Comandos que são, na prática, um script remoto: mostrados para copiar, nunca executados.
_REMOTE_MARKERS = ('|', 'irm ', 'iex', 'curl ', 'wget ')

# Argv com qualquer destes tokens não pode ser executado por nós.
_FORBIDDEN_TOKENS = ('|', '&', ';', '>', '<', '`', '$(', '||', '&&')
_SHELLS = {'sh', 'bash', 'zsh', 'cmd', 'cmd.exe', 'powershell', 'powershell.exe',
           'pwsh', 'pwsh.exe'}


def _is_remote_script(tokens: tuple[str, ...]) -> bool:
    texto = ' '.join(tokens).strip().lower()
    return any(marcador.strip() in texto for marcador in _REMOTE_MARKERS)


def _argv_is_safe(argv) -> tuple[bool, str]:
    """Rejeita shell, pipe e qualquer token com metacaractere."""
    if not isinstance(argv, (tuple, list)) or not argv:
        return False, 'sem argumentos'
    for token in argv:
        if not isinstance(token, str) or not token.strip():
            return False, 'argumento inválido'
        if any(proibido in token for proibido in _FORBIDDEN_TOKENS):
            return False, f'argumento com metacaractere de shell: {token!r}'
    executavel = argv[0].strip().lower()
    if executavel in _SHELLS:
        return False, 'comando passa por shell'
    return True, ''


def _install_from_tokens(plataforma: str, tokens: tuple[str, ...]) -> InstallCommand:
    """Classifica o comando oficial: argv fixo quando é executável, script quando é pipe."""
    if _is_remote_script(tokens):
        return InstallCommand(platform=plataforma, script=' '.join(tokens))
    # A tabela aceita tanto a linha inteira quanto os tokens já separados.
    try:
        tokens = tuple(shlex.split(' '.join(tokens)))
    except ValueError:
        return InstallCommand(platform=plataforma, script=' '.join(tokens))
    seguro, motivo = _argv_is_safe(tokens)
    if not seguro:
        # Guarda como script copiável: nunca executável, e sem inventar alternativa.
        return InstallCommand(platform=plataforma, script=' '.join(tokens))
    return InstallCommand(platform=plataforma, argv=tuple(tokens))


def _with_official(spec: AgentSpec) -> AgentSpec:
    """Anexa instalação/login oficiais ao spec, sem duplicar dados."""
    dados = OFICIAL.get(spec.id)
    if not dados:
        return spec
    por_plataforma = []
    for plataforma, tokens in (dados.get('install') or {}).items():
        comando = _install_from_tokens(plataforma, tuple(tokens))
        por_plataforma.append(replace(comando, url=dados.get('docs', spec.docs)))
    login = tuple(dados.get('login') or ())
    return replace(spec, install=tuple(por_plataforma), login=login,
                   login_note=dados.get('login_note', ''),
                   docs=dados.get('docs', spec.docs))


SPECS: tuple[AgentSpec, ...] = tuple(_with_official(spec) for spec in SPECS)
