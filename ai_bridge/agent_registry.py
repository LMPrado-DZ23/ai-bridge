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

import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from .adapters import execution
from .adapters.capabilities import probe as _probe_help
from .adapters.contract import LaunchPlan
from .adapters.wrappers import is_shim, resolve_launch

SCHEMA = 'ai_bridge.agents/v1'

# Versão de verdade tem x.y; um dígito solto (arg0) não conta.
_VERSION_RE = re.compile(r'\d+\.\d+')

PROBE_TIMEOUT_SECONDS = 6.0
VERSION_OUTPUT_LIMIT = 160
CACHE_TTL_SECONDS = 30.0

# Reason shown in the UI for every agent while the runner is not homologated.
EXECUTION_DISABLED_REASON = 'execução desativada nesta versão (descoberta somente)'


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
    ),
)

# Discovery results are cached briefly: the UI re-renders on every navigation.
_LOCK = threading.Lock()
_CACHE: dict = {'at': 0.0, 'payload': None}
# Capacidades custam um `--help` por chamada; a prévia da UI repete muito.
CAPABILITIES_TTL_SECONDS = 60.0
_CAPABILITIES: dict = {}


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


def _blank_entry(spec: AgentSpec) -> dict:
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
        'state': 'unavailable',
        'reason': '',
    }


def _describe(spec: AgentSpec, *, which=shutil.which, probe=_probe_version) -> dict:
    entry = _blank_entry(spec)

    if not spec.supports_current_platform():
        entry['state'] = 'unsupported_platform'
        entry['reason'] = f'sem suporte declarado para {sys.platform}'
        return entry

    path = None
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
    result = probe(executable, (*launch_args, *spec.version_args))
    entry['version_status'] = result['status']
    entry['version'] = result['version'] or None
    entry['version_detail'] = result['detail']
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


def discover(*, force: bool = False, which=shutil.which,
             probe=_probe_version) -> dict:
    """Return the discovery payload. Never raises for a single broken CLI."""
    now = time.time()
    with _LOCK:
        cached = _CACHE['payload']
        if not force and cached and (now - _CACHE['at']) < CACHE_TTL_SECONDS:
            return {**cached, 'cached': True}

    agents = [_describe(spec, which=which, probe=probe) for spec in SPECS]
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
