"""Contrato versionado do Adapter SDK (F2).

`SCHEMA` é o identificador que qualquer consumidor (desktop, CLI, MCP) usa para
validar o formato. Mudança incompatível exige novo sufixo de versão.

Vocabulário deliberadamente separado, porque a UI não pode confundi-los:

* ``installed``  — o arquivo existe;
* ``launchable`` — sabemos lançar sem shell (nativo ou via node);
* ``authenticated`` / ``tested`` — nunca inferidos de ``installed``;
* ``execution``  — só liga quando o adapter está homologado e há consentimento.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SCHEMA = 'ai_bridge.adapter/v1'

# Formas de lançamento aceitas. `shell` não existe de propósito.
VIA_NATIVE = 'native'
VIA_NODE = 'node-shim'

CAPABILITY_KEYS = ('discover', 'version', 'review', 'delegate', 'stream',
                   'cancel', 'prompt_stdin')


def capabilities(**overrides) -> dict:
    """Capacidades declaradas; o padrão é 'não verificado', nunca 'sim'."""
    base = {key: 'unverified' for key in CAPABILITY_KEYS}
    base['discover'] = True
    unknown = set(overrides) - set(CAPABILITY_KEYS)
    if unknown:
        raise ValueError(f'capacidade desconhecida: {sorted(unknown)}')
    base.update(overrides)
    return base


@dataclass(frozen=True)
class LaunchPlan:
    """Como iniciar o agente, sem shell e sem interpolação.

    ``argv`` final é ``(executable, *extra_args, *version_args)`` — o chamador
    nunca monta string de comando.
    """

    executable: str
    extra_args: tuple[str, ...] = ()
    via: str = VIA_NATIVE
    script: str = ''
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def argv_for(self, args: tuple[str, ...]) -> tuple[str, ...]:
        return (self.executable, *self.extra_args, *args)


@dataclass(frozen=True)
class Resolution:
    """Resultado da resolução: um plano válido ou o motivo da recusa."""

    plan: LaunchPlan | None
    state: str                  # native | node-shim | rejected
    reason: str = ''

    @property
    def launchable(self) -> bool:
        return self.plan is not None
