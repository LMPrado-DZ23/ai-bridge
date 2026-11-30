"""Modelo(s) que a própria CLI do agente já usa, lido da configuração dela.

Provedor criado a partir de uma sessão OAuth nasce sem modelos quando o backend não
expõe `/models` (caso do ChatGPT). Sem modelo o provedor não atende. Em vez de
inventar identificadores, aproveitamos o que a CLI do usuário já conhece:

* `codex`  — `model` do `~/.codex/config.toml`;
* `claude` — IDs de modelo presentes no binário do Claude Code instalado;
* `gemini` — `model` do `~/.gemini/settings.json`.

Tudo é leitura local e tolerante a falha: nada aqui derruba a criação do provedor.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

_MODEL_LINE = re.compile(r'^\s*model\s*=\s*["\']([^"\']+)["\']', re.M)
# Minor com 1-2 dígitos evita casar fragmento truncado (ex.: "claude-haiku-3-55").
# Só as famílias públicas: o binário também traz codinomes internos, que não
# são aceitos pela API e só poluiriam o seletor de modelos.
# Nome real: claude-<família>-<major>[-<minor de 1 dígito>][-<data de 8 dígitos>].
# Exigir minor de 1 dígito evita fragmentos como "claude-sonnet-4-20".
_CLAUDE_ID = re.compile(r'claude-(?:opus|sonnet|haiku)-\d+(?:-\d)?(?:-\d{8})?(?![\d-])')
_CHUNK = 8 * 1024 * 1024
_OVERLAP = 64
_CLAUDE_CACHE: list[str] | None = None


def _home(*parts: str) -> Path:
    return Path(os.path.expanduser('~')).joinpath(*parts)


def codex_catalog() -> list[dict]:
    """Modelos que o backend do ChatGPT oferece, segundo o cache do proprio CLI.

    `models_cache.json` guarda o catalogo com `slug`, `display_name` e
    `supported_in_api`. É a lista real: melhor do que herdar apenas o modelo do
    config.toml.
    """
    root = Path(os.environ.get('CODEX_HOME') or _home('.codex'))
    try:
        data = json.loads((root / 'models_cache.json').read_text(
            encoding='utf-8', errors='replace'))
    except (OSError, ValueError):
        return []
    models = data.get('models') if isinstance(data, dict) else None
    if not isinstance(models, list):
        return []
    found: list[dict] = []
    for item in models:
        if not isinstance(item, dict):
            continue
        slug = str(item.get('slug') or '').strip()
        if not slug or item.get('supported_in_api') is False:
            continue
        found.append({'id': slug, 'label': str(item.get('display_name') or slug)})
    return found


def _codex() -> str:
    root = Path(os.environ.get('CODEX_HOME') or _home('.codex'))
    try:
        text = (root / 'config.toml').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    match = _MODEL_LINE.search(text)
    return match.group(1).strip() if match else ''


def _claude_settings() -> str:
    for candidate in (_home('.claude', 'settings.json'), _home('.claude.json')):
        try:
            data = json.loads(candidate.read_text(encoding='utf-8', errors='replace'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            model = data.get('model') or (data.get('env') or {}).get('ANTHROPIC_MODEL')
            if isinstance(model, str) and model.strip():
                return model.strip()
    return ''


def claude_cli_path() -> Path | None:
    """Caminho do binário do Claude Code, se instalado."""
    override = os.environ.get('AI_BRIDGE_CLAUDE_CLI')
    if override:
        path = Path(override).expanduser()
        return path if path.is_file() else None
    found = shutil.which('claude')
    if not found:
        return None
    shim = Path(found)
    try:
        text = shim.read_text(encoding='utf-8', errors='replace')
    except OSError:
        text = ''
    match = re.search(r'node_modules[/\\]@anthropic-ai[/\\]claude-code[/\\]bin[/\\]claude\.exe',
                      text)
    if match:
        candidate = shim.parent / Path(match.group(0))
        if candidate.is_file():
            return candidate
    if shim.suffix.lower() == '.exe' and shim.is_file():
        return shim
    return None


def _scan_claude(path: Path) -> list[str]:
    """Lê o binário em blocos e devolve os IDs de modelo que ele conhece."""
    found: dict[str, None] = {}
    try:
        with path.open('rb') as handle:
            tail = b''
            while True:
                chunk = handle.read(_CHUNK)
                if not chunk:
                    break
                blob = (tail + chunk).decode('latin-1', 'ignore')
                for match in _CLAUDE_ID.finditer(blob):
                    found.setdefault(match.group(0), None)
                tail = chunk[-_OVERLAP:]
    except OSError:
        return []
    return list(found)


def claude_models() -> list[str]:
    """IDs de modelo do Claude Code instalado (cacheado por processo)."""
    global _CLAUDE_CACHE
    if _CLAUDE_CACHE is not None:
        return _CLAUDE_CACHE
    path = claude_cli_path()
    _CLAUDE_CACHE = _scan_claude(path) if path else []
    return _CLAUDE_CACHE


def _gemini() -> str:
    try:
        data = json.loads(_home('.gemini', 'settings.json').read_text(
            encoding='utf-8', errors='replace'))
    except (OSError, ValueError):
        return ''
    if isinstance(data, dict):
        model = data.get('model') or data.get('selectedModel') or ''
        if isinstance(model, str):
            return model.strip()
    return ''


_PRIMARY = {'codex': _codex, 'claude': _claude_settings, 'gemini': _gemini}


def hint_for(source: str) -> str:
    """Modelo preferido da CLI, ou '' quando não houver configuração legível."""
    reader = _PRIMARY.get(str(source or '').strip().lower())
    if reader is None:
        return ''
    try:
        return reader()
    except Exception:      # noqa: BLE001 - conveniência, nunca derruba a criação
        return ''


def models_for(source: str) -> list[dict]:
    """Modelos conhecidos pela CLI, como `{id, label}`, para semear um provedor."""
    name = str(source or '').strip().lower()
    if name == 'codex':
        catalog = codex_catalog()
        preferred = hint_for('codex')
        if preferred:
            catalog = ([{'id': preferred, 'label': preferred}]
                       + [item for item in catalog if item['id'] != preferred])
        return catalog
    if name == 'claude':
        ids = claude_models()
        preferred = _claude_settings()
        if preferred:
            ids = [preferred] + [item for item in ids if item != preferred]
        return [{'id': item, 'label': item} for item in ids]
    single = hint_for(name)
    return [{'id': single, 'label': single}] if single else []
