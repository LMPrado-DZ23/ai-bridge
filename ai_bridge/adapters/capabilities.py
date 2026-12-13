"""Verificação de capacidades por versão, a partir do `--help` real (F2).

Regra do contrato: **nada é declarado sem observação**. Cada agente traz uma
lista de flags *candidatas*; o probe responde apenas se a string aparece no
`--help` da versão instalada. Sem `--help` legível, tudo fica `None` (não
verificado), nunca `True`.

Flags de bypass de permissão/sandbox são proibidas por política: são removidas
da lista de candidatas e, se aparecerem no help, apenas registradas como
`forbidden_present` — nunca como capacidade utilizável.
"""
from __future__ import annotations

import hashlib

from .contract import LaunchPlan

SCHEMA = 'ai_bridge.capabilities/v1'

# Nunca habilitadas, nem quando a CLI as oferece (V4: sem bypass de aprovação).
FORBIDDEN_FLAGS = (
    '--allow-dangerously-skip-permissions',
    '--dangerously-skip-permissions',
    '--dangerously-bypass-approvals-and-sandbox',
    '--bypass-approvals',
    '--yolo',
    '--full-auto',
    '--no-sandbox',
)

HELP_TIMEOUT_SECONDS = 20.0
MAX_HELP_BYTES = 200_000


def sanitize_flags(declared) -> tuple[str, ...]:
    """Remove flags proibidas e duplicatas, preservando a ordem declarada."""
    seen = []
    for flag in declared or ():
        text = str(flag).strip()
        if not text or text.lower() in FORBIDDEN_FLAGS:
            continue
        if text not in seen:
            seen.append(text)
    return tuple(seen)


def forbidden_in(help_text: str) -> tuple[str, ...]:
    """Flags de bypass que a CLI oferece (registro, não permissão)."""
    text = help_text or ''
    return tuple(flag for flag in FORBIDDEN_FLAGS if flag in text)


def observe_flags(help_text: str | None, declared) -> dict:
    """`True`/`False` por flag observada; `None` quando não houve help."""
    flags = sanitize_flags(declared)
    if help_text is None:
        return {flag: None for flag in flags}
    return {flag: (flag in help_text) for flag in flags}


def digest(help_text: str | None) -> str:
    if not help_text:
        return ''
    return hashlib.sha256(help_text.encode('utf-8', 'replace')).hexdigest()


def probe(plan: LaunchPlan | None, declared, *, run, timeout: float = HELP_TIMEOUT_SECONDS) -> dict:
    """Run `--help` through the launch plan and classify what it offers.

    ``run`` is ``run(argv, timeout) -> {'status','output'}`` injected by the
    caller so this module performs no I/O by itself.
    """
    payload = {
        'ok': True,
        'schema': SCHEMA,
        'help': {'status': 'not_run', 'bytes': 0, 'digest': ''},
        'flags': observe_flags(None, declared),
        'forbidden_present': [],
        'execution_enabled': False,
    }
    if plan is None:
        payload['help']['status'] = 'not_launchable'
        return payload

    result = run(plan.argv_for(('--help',)), timeout)
    status = result.get('status', 'error')
    output = result.get('output') or ''
    if status == 'ok':
        output = output[:MAX_HELP_BYTES]
        payload['help'] = {'status': 'ok', 'bytes': len(output), 'digest': digest(output)}
        payload['flags'] = observe_flags(output, declared)
        payload['forbidden_present'] = list(forbidden_in(output))
    else:
        payload['help'] = {'status': status, 'bytes': len(output), 'digest': digest(output)}
    return payload
