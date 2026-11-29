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

import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 'ai_bridge.agents/v1'

PROBE_TIMEOUT_SECONDS = 6.0
VERSION_OUTPUT_LIMIT = 160
CACHE_TTL_SECONDS = 30.0

# Reason shown in the UI for every agent while the runner is not homologated.
EXECUTION_DISABLED_REASON = 'execução desativada nesta versão (descoberta somente)'

WRAPPER_SUFFIXES = ('.cmd', '.bat', '.ps1')


@dataclass(frozen=True)
class AgentSpec:
    """Static description of one supported coding-agent CLI."""

    id: str
    label: str
    description: str
    binaries: tuple[str, ...]
    docs: str = ''
    version_args: tuple[str, ...] = ('--version',)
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
    ),
    AgentSpec(
        id='claude',
        label='Claude Code',
        description='CLI da Anthropic; sessões de código com ferramentas locais.',
        binaries=('claude',),
        docs='https://docs.anthropic.com/en/docs/claude-code',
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


def _clean(text: str, limit: int = VERSION_OUTPUT_LIMIT) -> str:
    """Collapse whitespace, drop control chars and truncate for safe display."""
    stripped = ' '.join(str(text or '').split())
    cleaned = ''.join(ch for ch in stripped if ch >= ' ' or ch == '\t')
    return cleaned[:limit]


def _is_wrapper(path: str) -> bool:
    return Path(path).suffix.lower() in WRAPPER_SUFFIXES


def _probe_version(executable: str, args: tuple[str, ...],
                   timeout: float = PROBE_TIMEOUT_SECONDS) -> dict:
    """Run ``<cli> --version`` once. Never raises; reports a typed status."""
    creation_flags = 0
    if sys.platform == 'win32':
        creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        completed = subprocess.run(
            [executable, *args],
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
        return {'status': 'timeout', 'version': '',
                'detail': f'não respondeu a {args[0]} em {timeout:g}s'}
    except FileNotFoundError:
        return {'status': 'not_found', 'version': '', 'detail': 'executável desapareceu'}
    except OSError as exc:
        return {'status': 'error', 'version': '',
                'detail': f'falha ao executar: {type(exc).__name__}'}
    first_line = next((line for line in (completed.stdout or '').splitlines()
                       if line.strip()), '')
    version = _clean(first_line)
    if completed.returncode != 0:
        return {'status': 'error', 'version': version,
                'detail': f'exit {completed.returncode}'}
    if not any(ch.isdigit() for ch in version):
        # Some shims answer exit 0 with a human message ("CLI was not found").
        # A message without a version number is not proof of a working CLI.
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
        entry['reason'] = 'não encontrado no PATH (' + ', '.join(spec.binaries) + ')'
        return entry

    entry['path'] = path
    entry['installed'] = True
    if _is_wrapper(path):
        # Running a .cmd/.bat would require cmd.exe and re-introduce a shell.
        entry['state'] = 'wrapper_rejected'
        entry['reason'] = ('wrapper de shell (.cmd/.bat/.ps1) não é executado; '
                          'forneça um .exe nativo')
        entry['version_status'] = 'not_run'
        return entry

    entry['state'] = 'discovered'
    result = probe(path, spec.version_args)
    entry['version_status'] = result['status']
    entry['version'] = result['version'] or None
    entry['version_detail'] = result['detail']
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
        'unavailable': sum(1 for a in agents if a['state'] == 'unavailable'),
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
    """Drop the cached payload (tests and explicit UI refresh)."""
    with _LOCK:
        _CACHE['at'] = 0.0
        _CACHE['payload'] = None
