"""Homologação por agente — R5.

Regra que dá o nome ao módulo: **homologado só com execução real comprovada**. O que este
harness faz por padrão é tudo o que não custa nada:

1. descoberta, versão e hash do binário;
2. leitura do `--help` (capacidades observadas e flags);
3. viabilidade do plano de execução (adaptador + flags exigidas);
4. tentativa de submissão **sem aprovação**, para registrar *por que* está bloqueado.

Se a submissão for recusada por política/host, o estado é `BLOCKED_BY_EXTERNAL` com o
motivo exato — nunca `PASS`. Execução real só acontece com `allow_cost=True`, que exige
política válida, aprovação e orçamento do proprietário; sem isso o módulo não executa.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import time
from pathlib import Path

SCHEMA = 'ai_bridge.homologation/v1'
DEFAULT_TIMEOUT = 5
MAX_HASH_BYTES = 64 * 1024 * 1024

STATE_HOMOLOGATED = 'HOMOLOGATED'
STATE_BLOCKED = 'BLOCKED_BY_EXTERNAL'
STATE_NOT_RUN = 'NOT_RUN'
STATE_UNSUPPORTED = 'UNSUPPORTED'


def binary_digest(caminho: str | None) -> dict:
    """SHA-256 do binário (com teto de leitura declarado, não silencioso)."""
    if not caminho:
        return {'sha256': '', 'bytes': 0, 'truncated': False}
    try:
        alvo = Path(caminho)
        total = 0
        digest = hashlib.sha256()
        with alvo.open('rb') as handle:
            while True:
                bloco = handle.read(1024 * 1024)
                if not bloco:
                    break
                digest.update(bloco)
                total += len(bloco)
                if total >= MAX_HASH_BYTES:
                    return {'sha256': digest.hexdigest(), 'bytes': total, 'truncated': True}
        return {'sha256': digest.hexdigest(), 'bytes': total, 'truncated': False}
    except OSError as exc:
        return {'sha256': '', 'bytes': 0, 'truncated': False, 'error': str(exc)}


def _plan_state(agent: str) -> dict:
    """O adaptador sabe planejar? Sem executar nada."""
    from . import agent_registry
    from .adapters import execution

    modos = execution.supported_modes(agent)
    if not modos:
        return {'ok': False, 'reason': 'sem adaptador de execução implementado',
                'modes': [], 'unsupported': True}
    try:
        caps = agent_registry.probe_capabilities(agent)
        observado = caps.get('flags') or {}
        request = execution.build_request(agent, 'homologacao offline', os.getcwd(),
                                          mode=modos[0], consent=True)
        plano = execution.plan_run(request, agent_registry.launch_plan(agent), observado)
        return {'ok': True, 'modes': list(modos), 'argv_head': list(plano.argv[:3]),
                'stdin_prompt': plano.stdin_prompt}
    except Exception as exc:      # noqa: BLE001 - o motivo é a evidência
        return {'ok': False, 'modes': list(modos), 'reason': f'{type(exc).__name__}: {exc}'}


def _execution_state(agent: str, mode: str, allow_cost: bool) -> dict:
    """Tenta submeter; sem aprovação/orçamento registra o bloqueio, não executa."""
    from . import runtime

    if not allow_cost:
        try:
            resultado = runtime.submit(agent, mode, os.getcwd(), 'homologacao',
                                       approved=False)
        except Exception as exc:      # noqa: BLE001
            return {'attempted': False, 'state': STATE_BLOCKED,
                    'reason': f'{type(exc).__name__}: {exc}'}
        motivo = resultado.get('reason') or resultado.get('error') or 'não executado'
        return {'attempted': False, 'state': STATE_BLOCKED, 'reason': str(motivo),
                'blocked_by_policy': bool(resultado.get('blocked'))}

    resultado = runtime.submit(agent, mode, os.getcwd(), 'homologacao', approved=True)
    if resultado.get('ok'):
        return {'attempted': True, 'state': STATE_HOMOLOGATED, 'job': resultado.get('job')}
    return {'attempted': True, 'state': STATE_BLOCKED,
            'reason': str(resultado.get('reason') or resultado.get('error') or 'falhou')}


def run(agents=None, *, allow_cost: bool = False) -> dict:
    """Roda a homologação offline (ou real, se autorizado) para os agentes pedidos."""
    from . import agent_registry

    payload = agent_registry.discover()
    alvos = [item for item in payload['agents']
             if (agents is None or item['id'] in set(agents)) and item.get('installed')]

    linhas = []
    for agente in alvos:
        caminho = agente.get('path') or agente.get('resolved_path')
        plano = _plan_state(agente['id'])
        modo = (plano.get('modes') or ['delegate'])[0]
        execucao = _execution_state(agente['id'], modo, allow_cost)
        # Sem adaptador não é incompatibilidade: é trabalho pendente (NOT_RUN).
        # UNSUPPORTED fica reservado a incompatibilidade técnica comprovada.
        estado = (STATE_HOMOLOGATED if execucao['state'] == STATE_HOMOLOGATED
                  else (STATE_NOT_RUN if plano.get('unsupported') else STATE_BLOCKED))
        linhas.append({
            'agent': agente['id'],
            'installed': True,
            'version': agente.get('version'),
            'binary': caminho,
            'binary_digest': binary_digest(caminho),
            'plan': plano,
            'execution': execucao,
            'state': estado,
            'homologated': estado == STATE_HOMOLOGATED,
        })

    nao_instalados = [item['id'] for item in payload['agents']
                      if not item.get('installed') and (agents is None or item['id'] in set(agents))]

    return {
        'ok': True,
        'schema': SCHEMA,
        'at': time.time(),
        'host': {'platform': platform.platform(), 'python': platform.python_version()},
        'allow_cost': bool(allow_cost),
        'counts': {
            'tested': len(linhas),
            'homologated': len([item for item in linhas if item['homologated']]),
            'blocked': len([item for item in linhas if item['state'] == STATE_BLOCKED]),
            'not_run': len([item for item in linhas if item['state'] == STATE_NOT_RUN]),
            'not_installed': len(nao_instalados),
        },
        'agents': linhas,
        'not_installed': nao_instalados,
    }


def write_report(payload: dict, destino: Path) -> dict:
    caminho = Path(destino)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True),
                       encoding='utf-8')
    return {'ok': True, 'path': str(caminho), 'bytes': caminho.stat().st_size}


def markdown_rows(payload: dict) -> list[str]:
    """Uma linha por agente, no formato que entra na documentação."""
    linhas = ['| Agente | Versão | Binário (sha256) | Plano | Execução | Estado |',
              '|---|---|---|---|---|---|']
    for item in payload.get('agents') or []:
        digest = item['binary_digest']
        curto = (digest.get('sha256') or '—')[:12]
        if digest.get('truncated'):
            curto += ' (parcial)'
        plano = 'ok' if item['plan'].get('ok') else (item['plan'].get('reason') or 'falha')
        execucao = item['execution'].get('reason') or item['execution'].get('state')
        linhas.append(f"| {item['agent']} | {str(item['version'])[:24]} | `{curto}` | "
                      f"{plano} | {execucao} | **{item['state']}** |")
    return linhas
