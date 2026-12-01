"""Plugin opcional para Claude Code — R3 (fatia 1).

O plugin é um **processo separado**, sem núcleo de orquestração próprio: cada comando é
um arquivo Markdown do host que chama a CLI/MCP do AI Bridge. Nada de copiar lógica de
consenso, revisão ou fila para dentro do plugin.

Estrutura gerada (formato oficial de plugin do Claude Code):

```
ai-bridge/
├── .claude-plugin/plugin.json   # manifesto (nome kebab-case obrigatório)
├── commands/*.md                # comandos com frontmatter, um por verbo
├── hooks/hooks.json             # OPCIONAL: só com hooks=True
└── .mcp.json                    # aponta o servidor MCP embutido
```

O `review gate` é opt-in e tem limite de iterações, timeout, orçamento e interrupção —
sem esses limites ele não roda.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

PLUGIN_NAME = 'ai-bridge'
SCHEMA = 'ai_bridge.claude_plugin/v1'
DEFAULT_PLUGIN_DIR = Path.home() / '.claude' / 'plugins' / PLUGIN_NAME

# Cada comando é um wrapper fino. `{args}` é o texto que o usuário digitou.
COMMANDS: dict[str, dict] = {
    'setup': {
        'description': 'Diagnostica o AI Bridge e mostra o que falta para conectar.',
        'cli': 'doctor',
    },
    'doctor': {
        'description': 'Saúde do AI Bridge: proxy, política, agentes e tokens.',
        'cli': 'doctor',
    },
    'status': {
        'description': 'Estado da fila de tarefas e da política de execução.',
        'cli': 'jobs list',
    },
    'result': {
        'description': 'Resultado de uma tarefa pelo id.',
        'cli': 'jobs result {args}',
    },
    'cancel': {
        'description': 'Pede cancelamento de uma tarefa pelo id.',
        'cli': 'jobs cancel {args}',
    },
    'delegate': {
        'description': 'Delega a tarefa ao agente configurado (exige política e aprovação).',
        'cli': 'jobs submit --agent codex --mode delegate --prompt {args}',
    },
    'review': {
        'description': 'Analisa findings de revisão e mostra o relatório estruturado.',
        'cli': 'review check {args}',
    },
    'adversarial-review': {
        'description': 'Revisão adversarial: exige revisores independentes e aponta divergências.',
        'cli': 'consensus check {args}',
    },
    'consensus': {
        'description': 'Consolida votos independentes em um veredito com divergências.',
        'cli': 'consensus check {args}',
    },
    'rescue': {
        'description': 'Retoma uma tarefa travada com o contexto do job anterior.',
        'cli': 'jobs status {args}',
    },
    'transfer': {
        'description': 'Exporta handoff portátil para outro agente continuar.',
        'cli': 'handoff export --out {args}',
    },
}

COMMAND_TEMPLATE = """---
description: {description}
allowed-tools: Bash
---

Execute o AI Bridge para esta tarefa e devolva a saída ao usuário.
Não reimplemente orquestração aqui: o núcleo é a CLI.

```bash
ai-bridge {cli}
```
"""

HOOKS_TEMPLATE = {
    'hooks': {
        'SessionStart': [{
            'matcher': 'startup|resume',
            'hooks': [{'type': 'command', 'command': 'ai-bridge doctor --quiet || true'}],
        }],
        'Stop': [{
            'hooks': [{'type': 'command',
                       'command': 'ai-bridge gate check --stop-hook || true'}],
        }],
    }
}

GATE_SCHEMA = 'ai_bridge.review_gate/v1'
GATE_DEFAULTS = {'max_iterations': 3, 'timeout_seconds': 120, 'budget_tokens': 20000}


def plugin_dir() -> Path:
    return DEFAULT_PLUGIN_DIR


def manifest(version: str) -> dict:
    return {
        'name': PLUGIN_NAME,
        'version': version,
        'description': 'AI Bridge: orquestração e revisão entre agentes, sem duplicar o núcleo.',
        'author': {'name': 'Leandro Prado (DZ23)'},
        'license': 'MIT',
        'keywords': ['ai', 'orchestration', 'review', 'agents'],
        'commands': './commands',
        'mcpServers': './.mcp.json',
    }


def _version() -> str:
    from . import version

    return version.APP_VERSION


def build(dest: Path, hooks: bool = False, executable: str = 'ai-bridge') -> dict:
    """Gera o plugin em `dest` (sem instalar). Sobrescreve só o que é nosso."""
    destino = Path(dest)
    destino.mkdir(parents=True, exist_ok=True)
    (destino / '.claude-plugin').mkdir(exist_ok=True)
    (destino / 'commands').mkdir(exist_ok=True)

    (destino / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps(manifest(_version()), indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    escritos = []
    for nome, spec in COMMANDS.items():
        corpo = COMMAND_TEMPLATE.format(description=spec['description'],
                                        cli=spec['cli'].replace('ai-bridge', executable, 1))
        caminho = destino / 'commands' / f'{nome}.md'
        caminho.write_text(corpo, encoding='utf-8')
        escritos.append(str(caminho))

    (destino / '.mcp.json').write_text(json.dumps({
        'mcpServers': {PLUGIN_NAME: {
            'command': executable,
            'args': ['mcp', 'serve'],
        }},
    }, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    hooks_file = destino / 'hooks' / 'hooks.json'
    if hooks:
        (destino / 'hooks').mkdir(exist_ok=True)
        hooks_file.write_text(json.dumps(HOOKS_TEMPLATE, indent=2) + '\n', encoding='utf-8')
        hooks_escrito = True
    else:
        hooks_escrito = False

    return {
        'ok': True,
        'schema': SCHEMA,
        'path': str(destino),
        'commands': sorted(COMMANDS),
        'count': len(COMMANDS),
        'hooks': hooks_escrito,
        'files': escritos,
    }


def install(dest: Path | None = None, hooks: bool = False, force: bool = False,
            executable: str = 'ai-bridge') -> dict:
    """Instala em `~/.claude/plugins/ai-bridge` (ou `dest`), com recusa segura."""
    destino = Path(dest) if dest else plugin_dir()
    if destino.exists() and any(destino.iterdir()) and not force:
        if not (destino / '.claude-plugin' / 'plugin.json').is_file():
            return {'ok': False,
                    'error': f'{destino} já existe e não é um plugin do AI Bridge; '
                             'use --force para substituir'}
    resultado = build(destino, hooks=hooks, executable=executable)
    resultado['installed'] = True
    return resultado


def uninstall(dest: Path | None = None) -> dict:
    """Remove só o que é comprovadamente nosso."""
    destino = Path(dest) if dest else plugin_dir()
    manifesto = destino / '.claude-plugin' / 'plugin.json'
    if not destino.exists():
        return {'ok': True, 'removed': False, 'reason': 'não instalado'}
    try:
        dados = json.loads(manifesto.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'ok': False,
                'error': f'{destino} não é um plugin do AI Bridge (sem manifesto válido)'}
    if dados.get('name') != PLUGIN_NAME:
        return {'ok': False, 'error': f"plugin {dados.get('name')!r} não é o AI Bridge"}
    shutil.rmtree(destino)
    return {'ok': True, 'removed': True, 'path': str(destino)}


# ── review gate opt-in ──────────────────────────────────────────────────────

def gate_config(caminho: Path | None = None) -> dict:
    base = dict(GATE_DEFAULTS)
    alvo = Path(caminho) if caminho else plugin_dir().parent.parent / 'ai-bridge-gate.json'
    try:
        dados = json.loads(alvo.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        dados = {}
    if isinstance(dados, dict):
        for chave in GATE_DEFAULTS:
            if chave in dados:
                base[chave] = dados[chave]
    base['max_iterations'] = max(0, int(base['max_iterations']))
    base['timeout_seconds'] = max(1, int(base['timeout_seconds']))
    base['budget_tokens'] = max(0, int(base['budget_tokens']))
    return base


def gate_check(iteration: int, elapsed_seconds: float, spent_tokens: int,
               findings: int, config: dict | None = None) -> dict:
    """Decide se o gate continua ou para. Sem limites não há gate."""
    conf = config or gate_config()
    motivo = ''
    if iteration > int(conf['max_iterations']):
        motivo = 'max_iterations'
    elif elapsed_seconds > float(conf['timeout_seconds']):
        motivo = 'timeout'
    elif int(conf['budget_tokens']) and spent_tokens > int(conf['budget_tokens']):
        motivo = 'budget'
    elif findings <= 0:
        motivo = 'clean'
    decisao = 'stop' if motivo else 'continue'
    return {
        'ok': True,
        'schema': GATE_SCHEMA,
        'decision': decisao,
        'stop_reason': motivo,
        'interruptible': True,
        'checked_at': time.time(),
        'limits': conf,
        'observed': {'iteration': iteration, 'elapsed_seconds': elapsed_seconds,
                     'spent_tokens': spent_tokens, 'findings': findings},
    }
