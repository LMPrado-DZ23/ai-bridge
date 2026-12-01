"""Matriz de capacidades por agente e versão — R4.

Regra: **nada é inventado**. Cada capacidade vem de uma leitura real do `--help` da CLI
instalada e da versão que ela mesma reporta. Sem binário, sem `--help`, sem versão: a
capacidade é `unknown`, nunca `true`.

Duas camadas são registradas separadamente, porque são coisas diferentes:

* `launch` — comando de lançamento conhecido (`agents.COMMANDS`), usado pelo runner;
* `adapters` — modos do contrato de execução governada (`adapters.execution.ADAPTERS`).

Um agente pode ter lançamento e não ter adaptador. Isso não é incompatibilidade: é
trabalho pendente, e a matriz diz qual.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCHEMA = 'ai_bridge.agent_capabilities/v1'
CACHE_ENV = 'AI_BRIDGE_CAPABILITIES_CACHE'
CACHE_TTL_SECONDS = 7 * 86400
PROBE_TIMEOUT_SECONDS = 10.0
# CLIs com import pesado (aider) levam >10 s no primeiro `--help`; sem retry elas aparecem
# como "não observadas" mesmo instaladas, e a matriz mente sobre o motivo.
PROBE_TIMEOUT_SLOW_SECONDS = 45.0

# Como pedir ajuda a cada CLI. Só o que o próprio binário documenta.
HELP_ARGS = {
    'codex': ('--help',),
    'claude': ('--help',),
    'cursor': ('--help',),
    'copilot': ('--help',),
    'gemini': ('--help',),
    'opencode': ('--help',),
    'qwen': ('--help',),
    'aider': ('--help',),
    'rea-agents': ('--help',),
    'mistral': ('--help',),
    'kimi': ('--help',),
}

# Nome de flag observado no help → capacidade. Ausência significa "não observado".
FLAG_CAPABILITIES = {
    '-p': 'prompt_flag',
    '--print': 'prompt_flag',
    '--prompt': 'prompt_flag',
    'exec': 'exec_subcommand',
    'run': 'exec_subcommand',
    'review': 'review_subcommand',
    '--model': 'model_flag',
    '--output-format': 'output_format',
    '--json': 'json_output',
    '--message': 'prompt_flag',
    '--yes': 'non_interactive',
    '--yes-always': 'non_interactive',      # aider: sem isso ele pergunta e o job trava
    '-y': 'non_interactive',
}

_FLAG_RE = re.compile(r'(?<![\w-])(--?[a-zA-Z][\w-]*)')


def cache_path() -> Path:
    override = os.environ.get(CACHE_ENV)
    if override:
        return Path(override)
    from . import config

    try:
        base = config._config_file().parent
    except Exception:      # noqa: BLE001
        base = config.CONFIG_DIR
    return base / 'agent-capabilities.json'


def parse_flags(text: str) -> set[str]:
    """Flags citadas no texto de ajuda (sem inventar alias)."""
    return set(_FLAG_RE.findall(text or ''))


def capabilities_from_help(text: str) -> dict:
    flags = parse_flags(text)
    encontradas = {}
    for flag, capacidade in FLAG_CAPABILITIES.items():
        if flag in flags:
            encontradas[capacidade] = True
    # `-y` só conta como não-interativo quando o help fala de confirmação.
    if 'non_interactive' in encontradas and 'yes' not in (text or '').lower():
        encontradas.pop('non_interactive')
    return encontradas


def _run(comando: list[str], timeout: float = PROBE_TIMEOUT_SECONDS) -> dict:
    try:
        proc = subprocess.run(comando, capture_output=True, text=True, timeout=timeout,
                              encoding='utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError) as exc:
        return {'ok': False, 'error': f'{type(exc).__name__}: {exc}', 'text': ''}
    texto = (proc.stdout or '') + '\n' + (proc.stderr or '')
    return {'ok': True, 'code': proc.returncode, 'text': texto}


def _flags_for_display(texto: str, limite: int = 60) -> list[str]:
    """Flags observadas, com as que o AI Bridge usa primeiro (o resto é contexto)."""
    todas = parse_flags(texto)
    relevantes = sorted(flag for flag in todas if flag in FLAG_CAPABILITIES)
    outras = sorted(flag for flag in todas if flag not in FLAG_CAPABILITIES)
    return relevantes + outras[:max(0, limite - len(relevantes))]


def probe(agent: str, path: str | None) -> dict:
    """Lê o help de um agente instalado e devolve as capacidades observadas."""
    if not path:
        return {'observed': False, 'reason': 'binário não encontrado', 'help_chars': 0}
    args = HELP_ARGS.get(agent, ('--help',))
    resultado = _run([path, *args])
    lento = False
    if not resultado['ok'] and 'Timeout' in str(resultado.get('error', '')):
        resultado = _run([path, *args], timeout=PROBE_TIMEOUT_SLOW_SECONDS)
        lento = True
    if not resultado['ok']:
        return {'observed': False, 'reason': resultado['error'], 'help_chars': 0,
                'slow_retry': lento}
    texto = resultado['text']
    caps = capabilities_from_help(texto)
    return {
        'observed': bool(caps) or len(texto.strip()) > 0,
        'help_chars': len(texto),
        # Aider declara centenas de flags: cortar em ordem alfabética escondia
        # `--message` e `--yes-always`, e o adaptador ficava bloqueado sem motivo.
        'flags': _flags_for_display(texto),
        'capabilities': caps,
        'exit_code': resultado.get('code'),
        'slow_retry': lento,
    }


def _launch_command(agent: str) -> list[str] | None:
    from . import agents

    bruto = agents.COMMANDS.get(agent)
    return list(bruto) if bruto else None


def _adapter_modes(agent: str) -> list[str]:
    from .adapters import execution

    return sorted(execution.ADAPTERS.get(agent, {}))


def _load_cache() -> dict:
    try:
        dados = json.loads(cache_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _save_cache(dados: dict) -> None:
    caminho = cache_path()
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(dados, indent=2, sort_keys=True), encoding='utf-8')
    except OSError:
        pass


def matrix(force: bool = False, only_installed: bool = False) -> dict:
    """Monta a matriz. Usa cache de 7 dias, salvo `force`."""
    from . import agent_registry

    descoberta = agent_registry.discover(force=force)
    cache = {} if force else _load_cache()
    agora = time.time()
    linhas = []
    para_probar = []

    for agente in descoberta['agents']:
        ident = agente['id']
        entrada = cache.get(ident) or {}
        valida = (entrada.get('version') == agente.get('version')
                  and (agora - float(entrada.get('at') or 0)) < CACHE_TTL_SECONDS)
        linha = {
            'agent': ident,
            'installed': bool(agente.get('installed')),
            'state': agente.get('state'),
            'version': agente.get('version'),
            'launch': _launch_command(ident),
            'adapters': _adapter_modes(ident),
            'capabilities': (entrada.get('capabilities') or {}) if valida else {},
            'probe': 'cache' if valida else 'pending',
        }
        linhas.append(linha)
        if agente.get('installed') and not valida:
            para_probar.append((linha, agente))

    def _probar(item):
        linha, agente = item
        observado = probe(linha['agent'], agente.get('path') or agente.get('resolved_path'))
        linha['capabilities'] = observado.get('capabilities') or {}
        linha['probe'] = 'observed' if observado.get('observed') else 'unavailable'
        linha['probe_reason'] = observado.get('reason', '')
        linha['help_chars'] = observado.get('help_chars', 0)
        linha['flags_sample'] = observado.get('flags', [])[:12]
        return linha

    if para_probar:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for linha in pool.map(_probar, para_probar):
                pass
        for linha, _ in para_probar:
            cache[linha['agent']] = {'version': linha['version'], 'at': agora,
                                     'capabilities': linha['capabilities']}
        _save_cache(cache)

    if only_installed:
        linhas = [linha for linha in linhas if linha['installed']]

    return {
        'ok': True,
        'schema': SCHEMA,
        'counts': {
            'total': len(linhas),
            'installed': len([item for item in linhas if item['installed']]),
            'with_launch': len([item for item in linhas if item['launch']]),
            'with_adapters': len([item for item in linhas if item['adapters']]),
        },
        'agents': linhas,
    }


def summary_rows(payload: dict) -> list[dict]:
    """Linhas curtas para tabela de CLI/doc: agente, versão, adaptadores, capacidades."""
    linhas = []
    for item in payload.get('agents') or []:
        caps = item.get('capabilities') or {}
        marcadas = sorted(nome for nome, valor in caps.items() if valor)
        linhas.append({
            'agent': item['agent'],
            'version': item.get('version') or '—',
            'installed': 'sim' if item.get('installed') else 'não',
            'adapters': ','.join(item.get('adapters') or []) or '—',
            'launch': 'sim' if item.get('launch') else 'não',
            'capabilities': ','.join(marcadas) or '—',
        })
    return linhas
