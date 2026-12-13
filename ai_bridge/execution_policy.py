"""Política de execução (UX1): o gate deixa de ser constante no código.

Habilitar execução exige um arquivo de política criado pelo humano, apontado por
`AI_BRIDGE_POLICY_FILE`. Sem arquivo — ou com `enabled: false`, política expirada
ou fora do schema — nada executa. A autorização fica vinculada a **agente,
workspace, orçamento e validade**, como o contrato pede, e é auditável em disco.

Formato (`ai_bridge.policy/v1`):

```json
{
  "schema": "ai_bridge.policy/v1",
  "enabled": true,
  "agents": ["codex"],
  "workspace_roots": ["C:/work"],
  "max_timeout_seconds": 600,
  "max_output_bytes": 200000,
  "max_concurrent": 1,
  "max_queue": 50,
  "expires_at": "2026-12-31"
}
```
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

SCHEMA = 'ai_bridge.policy/v1'
POLICY_ENV = 'AI_BRIDGE_POLICY_FILE'
DEFAULT_POLICY_PATH = Path.home() / '.ai-bridge' / 'execution-policy.json'

MAX_TIMEOUT_CEILING = 1800
MAX_OUTPUT_CEILING = 10_000_000
MAX_QUEUE_CEILING = 1000


@dataclass(frozen=True)
class ExecutionPolicy:
    enabled: bool = False
    agents: tuple[str, ...] = ()
    workspace_roots: tuple[str, ...] = ()
    max_timeout_seconds: int = 300
    max_output_bytes: int = 200_000
    max_concurrent: int = 1
    max_queue: int = 50
    expires_at: str = ''
    source: str = ''
    reason: str = ''
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def expired(self, today: date | None = None) -> bool:
        if not self.expires_at:
            return False
        try:
            limit = date.fromisoformat(str(self.expires_at))
        except ValueError:
            return True          # data inválida não deve liberar nada
        return (today or date.today()) > limit

    def allows(self) -> bool:
        return bool(self.enabled and self.agents and self.workspace_roots
                    and not self.expired())


DISABLED = ExecutionPolicy(reason='nenhuma política de execução configurada')


def _policy_path(path=None) -> Path:
    override = path or os.environ.get(POLICY_ENV)
    return Path(override) if override else DEFAULT_POLICY_PATH


def load_policy(path=None) -> ExecutionPolicy:
    """Lê a política. Qualquer problema resulta em política **desligada**."""
    file = _policy_path(path)
    if not file.is_file():
        return ExecutionPolicy(reason=f'política ausente: {file}')

    try:
        data = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return ExecutionPolicy(source=str(file), reason=f'política ilegível: {type(exc).__name__}')

    if not isinstance(data, dict):
        return ExecutionPolicy(source=str(file), reason='política com formato inesperado')
    if data.get('schema') != SCHEMA:
        return ExecutionPolicy(source=str(file), reason=f'schema inesperado: {data.get("schema")!r}')

    agents = tuple(str(a) for a in (data.get('agents') or []) if str(a).strip())
    roots = tuple(str(r) for r in (data.get('workspace_roots') or []) if str(r).strip())
    warnings = []
    try:
        timeout = int(data.get('max_timeout_seconds', 300))
    except (TypeError, ValueError):
        timeout, _ = 300, warnings.append('max_timeout_seconds inválido; usando 300')
    try:
        output = int(data.get('max_output_bytes', 200_000))
    except (TypeError, ValueError):
        output = 200_000
        warnings.append('max_output_bytes inválido; usando 200000')
    try:
        concurrent = max(1, int(data.get('max_concurrent', 1)))
    except (TypeError, ValueError):
        concurrent = 1
        warnings.append('max_concurrent inválido; usando 1')

    if timeout > MAX_TIMEOUT_CEILING:
        timeout = MAX_TIMEOUT_CEILING
        warnings.append('max_timeout_seconds truncado no limite')
    if output > MAX_OUTPUT_CEILING:
        output = MAX_OUTPUT_CEILING
        warnings.append('max_output_bytes truncado no limite')
    try:
        queue = max(1, int(data.get('max_queue', 50)))
    except (TypeError, ValueError):
        queue = 50
        warnings.append('max_queue inválido; usando 50')
    if queue > MAX_QUEUE_CEILING:
        queue = MAX_QUEUE_CEILING
        warnings.append('max_queue truncado no limite')

    if not agents:
        warnings.append('nenhum agente autorizado')
    if not roots:
        warnings.append('nenhuma raiz de workspace autorizada')

    return ExecutionPolicy(
        enabled=bool(data.get('enabled')) is True,
        agents=agents,
        workspace_roots=roots,
        max_timeout_seconds=timeout,
        max_output_bytes=output,
        max_concurrent=concurrent,
        max_queue=queue,
        expires_at=str(data.get('expires_at') or ''),
        source=str(file),
        warnings=tuple(warnings),
    )


def check(policy: ExecutionPolicy, *, agent: str, workspace, timeout: int,
          max_output: int) -> tuple[bool, str]:
    """Diz se o pedido cabe na política. Devolve (permitido, motivo)."""
    if not policy.enabled:
        return False, policy.reason or 'execução desativada pela política'
    if policy.expired():
        return False, f'política expirada em {policy.expires_at}'
    if agent not in policy.agents:
        return False, f'agente não autorizado pela política: {agent!r}'
    if int(timeout) > policy.max_timeout_seconds:
        return False, (f'timeout {timeout}s acima do permitido '
                       f'({policy.max_timeout_seconds}s)')
    if int(max_output) > policy.max_output_bytes:
        return False, (f'saída {max_output} bytes acima do permitido '
                       f'({policy.max_output_bytes} bytes)')
    if not policy.workspace_roots:
        return False, 'política sem raiz de workspace autorizada'

    target = Path(workspace)
    try:
        resolved = target.resolve(strict=True)
    except OSError:
        return False, f'workspace inacessível: {target}'
    for root in policy.workspace_roots:
        try:
            base = Path(root).resolve(strict=True)
        except OSError:
            continue
        try:
            # normcase: no Windows `C:\Work` e `c:\work` são o mesmo diretório.
            base_norm = os.path.normcase(str(base))
            target_norm = os.path.normcase(str(resolved))
            if os.path.commonpath([base_norm, target_norm]) == base_norm:
                return True, ''
        except ValueError:
            continue
    return False, 'workspace fora das raízes autorizadas'
