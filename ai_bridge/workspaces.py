"""Workspaces autorizados (F6): cadastro validado e estado git somente leitura.

O V4 pede *"projetos autorizados, worktrees, diffs, branches, mudanças não
commitadas"*. Este módulo mantém a lista de raízes que o usuário autorizou,
valida cada caminho e reporta o estado do repositório **sem executar nada**.

Regras:

* caminho precisa existir, ser diretório e resolver (symlink) para um caminho real;
* duplicata é recusada comparando o caminho resolvido (não a string);
* entradas cujo diretório desapareceu são marcadas `missing`, não removidas sozinhas;
* git é consultado com `subprocess` sem shell, com timeout, e falha degrada para
  `git: False` em vez de inventar estado.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

SCHEMA = 'ai_bridge.workspaces/v1'
MAX_WORKSPACES = 20
GIT_TIMEOUT = 10.0


class WorkspaceError(ValueError):
    """Caminho inválido ou operação não permitida."""


def store_path(root=None) -> Path:
    override = os.environ.get('AI_BRIDGE_WORKSPACES_FILE')
    if override:
        return Path(override)
    base = Path(root) if root else Path.home() / '.ai-bridge'
    return base / 'workspaces.json'


def _load(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    entries = data.get('workspaces') if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict) and entry.get('path')]


def _save(path: Path, entries: list[dict]) -> None:
    # O arquivo é 0600; o diretório também não deve ser legível por outros.
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    payload = json.dumps({'schema': SCHEMA, 'workspaces': entries}, indent=2,
                         ensure_ascii=False)
    tmp = path.with_name(path.name + '.tmp')
    descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                         | getattr(os, 'O_BINARY', 0), 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
        handle.write(payload)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def normalize_path(raw) -> Path:
    """Resolve e valida um caminho de workspace."""
    text = str(raw or '').strip().strip('"')
    if not text:
        raise WorkspaceError('informe o caminho do workspace')
    candidate = Path(text).expanduser()
    if not candidate.exists():
        raise WorkspaceError(f'caminho não existe: {candidate}')
    if not candidate.is_dir():
        raise WorkspaceError(f'não é um diretório: {candidate}')
    try:
        return candidate.resolve(strict=True)
    except OSError as exc:
        raise WorkspaceError(f'caminho inacessível: {candidate}') from exc


def _git(workspace: Path, *args: str) -> str:
    try:
        completed = subprocess.run(
            ['git', '-C', str(workspace), *args], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=GIT_TIMEOUT, shell=False,
            errors='replace')
    except (OSError, subprocess.SubprocessError):
        return ''
    return completed.stdout if completed.returncode == 0 else ''


def git_state(workspace) -> dict:
    """Estado do repositório: nada aqui escreve ou executa código do projeto.

    Um diretório comum **dentro** de um repositório também responde `git: True`;
    por isso `is_repo_root` e `repo_root` são explícitos — a UI não deve tratar
    uma subpasta como raiz do projeto.
    """
    root = Path(workspace)
    inside = _git(root, 'rev-parse', '--is-inside-work-tree').strip()
    if inside != 'true':
        return {'git': False, 'is_repo_root': False, 'repo_root': ''}
    toplevel = _git(root, 'rev-parse', '--show-toplevel').strip()
    try:
        is_root = bool(toplevel) and Path(toplevel).resolve() == root.resolve()
    except OSError:
        is_root = False
    branch = _git(root, 'rev-parse', '--abbrev-ref', 'HEAD').strip()
    sha = _git(root, 'rev-parse', 'HEAD').strip()
    status = _git(root, 'status', '--porcelain')
    changed = [line for line in status.splitlines() if line.strip()]
    worktrees = [line for line in _git(root, 'worktree', 'list', '--porcelain').splitlines()
                 if line.startswith('worktree ')]
    return {
        'git': True,
        'is_repo_root': is_root,
        'repo_root': toplevel,
        'branch': branch,
        'sha': sha[:12],
        'dirty': bool(changed),
        'changed_files': len(changed),
        'worktrees': max(0, len(worktrees) - 1),
    }


def describe(entry: dict) -> dict:
    path = Path(entry['path'])
    if not path.is_dir():
        return {**entry, 'exists': False, 'git': False, 'label': entry.get('label', '')}
    resolved = path.resolve()
    return {
        'path': str(resolved),
        'label': entry.get('label') or resolved.name,
        'added_at': entry.get('added_at', ''),
        'exists': True,
        **git_state(resolved),
    }


def listing(path: Path | None = None) -> list[dict]:
    return [describe(entry) for entry in _load(path or store_path())]


def add(raw_path, *, label: str = '', path: Path | None = None) -> dict:
    target = normalize_path(raw_path)
    file = path or store_path()
    entries = _load(file)
    resolved = str(target)
    if any(Path(entry['path']).resolve() == target for entry in entries if Path(entry['path']).exists()):
        raise WorkspaceError(f'workspace já cadastrado: {resolved}')
    if len(entries) >= MAX_WORKSPACES:
        raise WorkspaceError(f'limite de {MAX_WORKSPACES} workspaces atingido')
    entry = {'path': resolved, 'label': str(label or target.name)[:80],
             'added_at': time.strftime('%Y-%m-%dT%H:%M:%S')}
    entries.append(entry)
    _save(file, entries)
    return describe(entry)


def remove(raw_path, path: Path | None = None) -> bool:
    target = Path(str(raw_path or '').strip()).expanduser()
    try:
        target = target.resolve()
    except OSError:
        pass
    file = path or store_path()
    entries = _load(file)
    remaining = [entry for entry in entries
                 if Path(entry['path']).resolve() != target]
    if len(remaining) == len(entries):
        raise WorkspaceError(f'workspace não cadastrado: {target}')
    _save(file, remaining)
    return True


def prune(path: Path | None = None) -> int:
    """Remove entradas cujo diretório desapareceu. Devolve quantas saíram."""
    file = path or store_path()
    entries = _load(file)
    remaining = [entry for entry in entries if Path(entry['path']).is_dir()]
    removed = len(entries) - len(remaining)
    if removed:
        _save(file, remaining)
    return removed


def paths(path: Path | None = None) -> list[str]:
    """Caminhos válidos, para preencher seletores na UI."""
    return [item['path'] for item in listing(path) if item.get('exists')]
