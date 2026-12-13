"""Contrato de execução (F2): descreve uma execução, não a executa.

Este módulo responde "qual é o argv exato, com quais limites e sob qual
consentimento" e **para aí**. Quem executa é o supervisor (F3), sob gate.

Regras que o desenho impõe:

* só entram flags **observadas** no `--help` da versão instalada; uma flag
  declarada mas não verificada bloqueia o plano em vez de virar fé;
* modo `review` só existe para agente que oferece um subcomando de revisão
  real (Codex: `review`); caso contrário é ``Unsupported`` — não simulamos
  revisão somente-leitura com um prompt;
* quando a CLI documenta leitura por stdin (`codex exec -`), o prompt **não**
  vai em `argv` (mitiga o achado S5, prompt visível na lista de processos);
* este módulo **não** decide se pode executar: quem decide é a política
  (`execution_policy`), consultada pelo `runtime`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

from .contract import LaunchPlan

SCHEMA = 'ai_bridge.run/v1'

MAX_PROMPT_BYTES = 64 * 1024
MODES = ('review', 'delegate')

DEFAULT_TIMEOUT_SECONDS = 300
MAX_TIMEOUT_SECONDS = 1800
DEFAULT_MAX_OUTPUT_BYTES = 200_000
MAX_MAX_OUTPUT_BYTES = 10_000_000


class Unsupported(ValueError):
    """O agente/modo não é suportado com o que foi observado no --help."""


@dataclass(frozen=True)
class Limits:
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES

    def validate(self) -> None:
        if not 1 <= int(self.timeout_seconds) <= MAX_TIMEOUT_SECONDS:
            raise ValueError('timeout fora do intervalo permitido')
        if not 1 <= int(self.max_output_bytes) <= MAX_MAX_OUTPUT_BYTES:
            raise ValueError('limite de saída fora do intervalo permitido')


@dataclass(frozen=True)
class RunRequest:
    agent: str
    prompt: str
    workspace: Path
    mode: str
    limits: Limits = field(default_factory=Limits)
    consent: bool = False
    allowed_roots: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunPlan:
    agent: str
    mode: str
    argv: tuple[str, ...]
    stdin_prompt: bool
    cwd: str
    limits: Limits
    executed: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {
            'schema': SCHEMA,
            'agent': self.agent,
            'mode': self.mode,
            'argv': list(self.argv),
            'stdin_prompt': self.stdin_prompt,
            'cwd': self.cwd,
            'timeout_seconds': self.limits.timeout_seconds,
            'max_output_bytes': self.limits.max_output_bytes,
            'executed': False,
            'warnings': list(self.warnings),
        }


# Como lançar cada agente, sempre a partir de flags observadas no help.
# `required` são capacidades que precisam estar True para o modo valer.
ADAPTERS: dict[str, dict[str, dict]] = {
    'codex': {
        # `codex review` existe e aceita instruções; `-` lê de stdin.
        'review': {'prefix': ('review',), 'required': ('review',), 'stdin_prompt': True},
        # `codex exec` roda não-interativo; `-` lê de stdin.
        'delegate': {'prefix': ('exec',), 'required': ('exec',), 'stdin_prompt': True},
    },
    'claude': {
        # `-p` é o modo não-interativo; não há subcomando de revisão verificado.
        'delegate': {'prefix': ('-p',), 'required': ('-p',), 'stdin_prompt': False},
    },
    # Os quatro abaixo vieram do help das versões instaladas em 2026-12-01:
    # copilot `-p/--prompt`, opencode `run [message..]`, qwen `-p/--prompt`,
    # kimi `-p, --prompt <prompt>`. O prompt vai em argv (nenhum declara stdin).
    'copilot': {
        'delegate': {'prefix': ('-p',), 'required': ('--prompt',), 'stdin_prompt': False},
    },
    'opencode': {
        'delegate': {'prefix': ('run',), 'required': ('opencode run',),
                     'stdin_prompt': False},
    },
    'qwen': {
        'delegate': {'prefix': ('-p',), 'required': ('--prompt',), 'stdin_prompt': False},
    },
    'kimi': {
        'delegate': {'prefix': ('-p',), 'required': ('--prompt',), 'stdin_prompt': False},
    },
    # Medidos em 2026-12-01: aider anuncia `[--message COMMAND]` e `--yes-always`
    # (sem `--yes-always` ele pergunta antes de aplicar edição, o que travaria o job);
    # vibe anuncia `-p, --prompt [<PROMPT>]`. Nenhum dos dois declara revisão.
    'aider': {
        'delegate': {'prefix': ('--message',), 'required': ('--message', '--yes-always'),
                     'stdin_prompt': False, 'extra': ('--yes-always',)},
    },
    'vibe': {
        'delegate': {'prefix': ('-p',), 'required': ('--prompt',), 'stdin_prompt': False},
    },
}


def supported_modes(agent: str) -> tuple[str, ...]:
    return tuple(ADAPTERS.get(agent, {}))


def _is_within(root: Path, allowed_roots) -> bool:
    if not allowed_roots:
        return True
    for entry in allowed_roots:
        try:
            base = Path(entry).resolve(strict=True)
        except OSError:
            continue
        try:
            if os.path.commonpath([str(base), str(root)]) == str(base):
                return True
        except ValueError:
            continue
    return False


def prepare_request(agent: str, prompt: str, workspace, *, mode: str,
                    allowed_roots=(), limits: Limits | None = None) -> RunRequest:
    """Valida tudo menos o consentimento — usado para pré-visualizar."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('prompt vazio')
    # No claude o prompt vai em `argv` (`-p`): acima do limite de linha de comando
    # do Windows (32k) o spawn falha com OSError 206. Recusar cedo é mais claro.
    if len(prompt.encode('utf-8', 'replace')) > MAX_PROMPT_BYTES:
        raise ValueError(
            f'prompt acima de {MAX_PROMPT_BYTES // 1024} KiB; resuma ou use arquivos')
    if mode not in MODES:
        raise ValueError(f'modo inválido: {mode!r}')

    limits = limits or Limits()
    limits.validate()

    if agent not in ADAPTERS:
        raise Unsupported(f'agente sem adaptador de execução: {agent!r}')
    if mode not in ADAPTERS[agent]:
        raise Unsupported(
            f'{agent}: modo {mode!r} não suportado '
            f'(suportados: {", ".join(supported_modes(agent)) or "nenhum"})')

    path = Path(workspace)
    if str(path).startswith(('\\\\', '//')):
        raise ValueError('workspace em caminho UNC não é permitido')
    try:
        root = path.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f'workspace inacessível: {path}') from exc
    if not root.is_dir():
        raise ValueError('workspace precisa ser um diretório')
    if not _is_within(root, allowed_roots):
        raise PermissionError('workspace fora das raízes autorizadas')

    return RunRequest(agent=agent, prompt=prompt, workspace=root, mode=mode,
                      limits=limits, consent=False,
                      allowed_roots=tuple(str(item) for item in allowed_roots))


def build_request(agent: str, prompt: str, workspace, *, mode: str,
                  consent: bool = False, allowed_roots=(), limits: Limits | None = None) -> RunRequest:
    """Prepara e exige consentimento explícito (execução de verdade)."""
    request = prepare_request(agent, prompt, workspace, mode=mode,
                              allowed_roots=allowed_roots, limits=limits)
    if consent is not True:
        raise PermissionError('execução exige consentimento explícito')
    return replace(request, consent=True)


def plan_run(request: RunRequest, launch: LaunchPlan | None, observed: dict) -> RunPlan:
    """Monta o plano de execução a partir do que foi observado no help."""
    if launch is None:
        raise Unsupported(f'{request.agent}: sem plano de lançamento')

    spec = ADAPTERS[request.agent][request.mode]
    missing = [flag for flag in spec['required'] if observed.get(flag) is not True]
    if missing:
        raise Unsupported(
            f'{request.agent}: flag(s) não verificadas no --help: {", ".join(missing)}')

    warnings = []
    stdin_prompt = bool(spec['stdin_prompt'])
    if stdin_prompt:
        tail: tuple[str, ...] = ('-',)          # prompt vai por stdin
    else:
        if request.prompt.startswith('-'):
            raise ValueError('prompt não pode começar com "-" quando vai em argv')
        # `extra` são flags que precisam vir depois do valor do prompt (aider: --yes-always,
        # sem a qual ele pergunta antes de aplicar edição e o job travaria).
        tail = (request.prompt, *spec.get('extra', ()))
        warnings.append('prompt vai em argv (a CLI não declara leitura por stdin)')
    warnings.append('execução desligada: este plano não foi executado')

    argv = launch.argv_for((*spec['prefix'], *tail))
    return RunPlan(agent=request.agent, mode=request.mode, argv=argv,
                   stdin_prompt=stdin_prompt, cwd=str(request.workspace),
                   limits=request.limits, warnings=tuple(warnings))
