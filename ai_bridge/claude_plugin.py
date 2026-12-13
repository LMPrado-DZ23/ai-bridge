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
        # Não é retomada nativa: prompt e saída não são persistidos, então o contexto
        # precisa ser reenviado por quem chama.
        'description': ('Reenvia uma tarefa travada como nova execução, com o contexto que '
                        'você passar (não é retomada nativa do agente).'),
        'cli': 'jobs resume {args}',
    },
    'transfer': {
        'description': 'Exporta handoff portátil para outro agente continuar.',
        'cli': 'handoff export --out {args}',
    },
}

COMMAND_BODY = """
Execute o AI Bridge para esta tarefa e devolva a saída ao usuário.
Não reimplemente orquestração aqui: o núcleo é a CLI.

```bash
{binary} {cli}
```
"""


def command_text(description: str, cli: str, binary: str = 'ai-bridge') -> str:
    """Markdown do comando com frontmatter YAML válido.

    A descrição é serializada por `yaml.safe_dump`: texto com dois-pontos
    (ex.: "Saúde do AI Bridge: proxy, ...") quebrava o parser do host e o comando
    carregava com metadados vazios — reprovado por `claude plugin validate`.
    """
    import yaml

    front = yaml.safe_dump({'description': description, 'allowed-tools': 'Bash'},
                           sort_keys=False, allow_unicode=True).strip()
    corpo = COMMAND_BODY.format(binary=binary, cli=cli.replace('ai-bridge', binary, 1))
    return f"---\n{front}\n---\n{corpo}"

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


ICON_SIZE = 512


def build_icon(destino: Path) -> dict:
    """Gera ícone quadrado PNG (o host recusa SVG/WebP e avisa quando falta)."""
    try:
        from PIL import Image, ImageDraw
    except Exception as exc:      # noqa: BLE001 - sem Pillow, só registra
        return {'ok': False, 'error': f'Pillow indisponível: {exc}'}
    alvo = destino / '.claude-plugin' / 'icon.png'
    alvo.parent.mkdir(parents=True, exist_ok=True)
    imagem = Image.new('RGB', (ICON_SIZE, ICON_SIZE), (14, 17, 23))
    desenho = ImageDraw.Draw(imagem)
    margem = ICON_SIZE // 10
    desenho.rounded_rectangle(
        (margem, margem, ICON_SIZE - margem, ICON_SIZE - margem),
        radius=ICON_SIZE // 8, fill=(108, 92, 231))
    # duas "pontes" (arcos) representando a ligação entre os lados
    espessura = ICON_SIZE // 14
    desenho.arc((margem * 2, ICON_SIZE // 3, ICON_SIZE - margem * 2, ICON_SIZE - margem * 2),
                start=200, end=340, fill=(255, 255, 255), width=espessura)
    desenho.arc((margem * 2, margem * 2, ICON_SIZE - margem * 2, ICON_SIZE // 2 + margem),
                start=20, end=160, fill=(255, 255, 255), width=espessura)
    desenho.ellipse((ICON_SIZE // 2 - espessura, ICON_SIZE // 2 - espessura,
                     ICON_SIZE // 2 + espessura, ICON_SIZE // 2 + espessura),
                    fill=(255, 255, 255))
    imagem.save(alvo, 'PNG', optimize=True)
    return {'ok': True, 'path': str(alvo), 'bytes': alvo.stat().st_size}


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
    icone = build_icon(destino)

    escritos = []
    for nome, spec in COMMANDS.items():
        corpo = command_text(spec['description'], spec['cli'], executable)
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
        'icon': icone,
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

    # Remoção cirúrgica: `rmtree` apagaria também arquivos que o usuário criou dentro do
    # plugin. Só sai o que o próprio AI Bridge gera, e cada arquivo de comando só sai se o
    # conteúdo ainda for o gerado (comparação com o que build() produziria).
    removidos: list[str] = []
    preservados: list[str] = []
    executavel = 'ai-bridge'
    esperado = {nome: command_text(spec['description'], spec['cli'], executavel)
                for nome, spec in COMMANDS.items()}
    pasta_comandos = destino / 'commands'
    if pasta_comandos.is_dir():
        for arquivo in sorted(pasta_comandos.glob('*.md')):
            nosso = esperado.get(arquivo.stem)
            try:
                atual = arquivo.read_text(encoding='utf-8')
            except OSError:
                atual = ''
            if nosso is not None and atual.strip() == nosso.strip():
                arquivo.unlink()
                removidos.append(str(arquivo.relative_to(destino)))
            else:
                preservados.append(str(arquivo.relative_to(destino)))
    for relativo in ('.claude-plugin/plugin.json', '.claude-plugin/marketplace.json',
                     '.claude-plugin/icon.png', '.mcp.json', 'hooks/hooks.json',
                     'README.md'):
        alvo = destino / relativo
        if alvo.is_file():
            alvo.unlink()
            removidos.append(relativo)
    for pasta in ('hooks', '.claude-plugin', 'commands'):
        caminho = destino / pasta
        if caminho.is_dir() and not any(caminho.iterdir()):
            caminho.rmdir()
    if preservados:
        return {'ok': True, 'removed': True, 'path': str(destino), 'removed_files': removidos,
                'preserved_files': preservados,
                'reason': 'arquivos do usuário preservados: ' + ', '.join(preservados)}
    try:
        destino.rmdir()
    except OSError:
        pass
    # Caso comum mantém o contrato enxuto; o detalhe só aparece quando algo do usuário
    # foi preservado (é a informação que importa).
    return {'ok': True, 'removed': True, 'path': str(destino)}


VALIDATE_SCHEMA = 'ai_bridge.plugin_validate/v1'


def validate(dest: Path | None = None, host: str = 'claude') -> dict:
    """Valida o plugin com o próprio host (`claude plugin validate <path>`).

    Não abre sessão e não executa inferência: é o validador offline do host. Sem o
    binário, o estado é NOT_RUN — nunca PASS por ausência de prova.
    """
    import shutil
    import subprocess

    destino = Path(dest) if dest else plugin_dir()
    if not destino.exists():
        return {'ok': False, 'schema': VALIDATE_SCHEMA, 'state': 'NOT_RUN',
                'error': f'{destino} não existe'}
    binario = shutil.which(host)
    if not binario:
        return {'ok': True, 'schema': VALIDATE_SCHEMA, 'state': 'NOT_RUN',
                'reason': f'{host} não está no PATH; validação do host não executada'}
    try:
        proc = subprocess.run([binario, 'plugin', 'validate', str(destino)],
                              capture_output=True, text=True, timeout=120,
                              encoding='utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError) as exc:
        return {'ok': False, 'schema': VALIDATE_SCHEMA, 'state': 'NOT_RUN',
                'error': f'{type(exc).__name__}: {exc}'}
    saida = ((proc.stdout or '') + (proc.stderr or '')).strip()
    # O validador usa ">" para erros e também para notas (inventário, raiz do repo):
    # só entra o que vem depois de uma linha "Found N error(s)".
    import re as _re

    marcador = _re.compile(r'found\s+\d+\s+error', _re.IGNORECASE)
    erros = []
    coletando = False
    for linha in saida.splitlines():
        limpa = linha.strip()
        if marcador.search(limpa):
            coletando = True
            erros.append(limpa)
            continue
        if coletando and limpa.startswith('>'):
            erros.append(limpa)
        elif coletando and limpa:
            # linha não-vazia e sem '>' encerra o bloco de erro
            coletando = False
    estado = 'PASS' if proc.returncode == 0 else 'FAIL'
    return {'ok': proc.returncode == 0, 'schema': VALIDATE_SCHEMA, 'state': estado,
            'exit_code': proc.returncode, 'errors': erros[:20],
            'output_tail': saida.splitlines()[-12:],
            'host': binario}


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
