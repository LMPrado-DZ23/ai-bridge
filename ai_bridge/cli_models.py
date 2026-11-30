"""Modelo que a própria CLI do agente já usa, lido da configuração dela.

Provedor criado a partir de uma sessão OAuth nasce sem modelos quando o backend não
expõe `/models` (caso do ChatGPT). Sem modelo o provedor não atende. Em vez de
inventar identificadores, aproveitamos o modelo que a CLI do usuário já escolheu:
ele existe, está em uso e é o que a pessoa espera.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

_MODEL_LINE = re.compile(r'^\s*model\s*=\s*["\']([^"\']+)["\']', re.M)


def _home(*parts: str) -> Path:
    return Path(os.path.expanduser('~')).joinpath(*parts)


def _codex() -> str:
    root = Path(os.environ.get('CODEX_HOME') or _home('.codex'))
    config = root / 'config.toml'
    try:
        text = config.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    match = _MODEL_LINE.search(text)
    return match.group(1).strip() if match else ''


def _claude() -> str:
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


def _gemini() -> str:
    for candidate in (_home('.gemini', 'settings.json'),):
        try:
            data = json.loads(candidate.read_text(encoding='utf-8', errors='replace'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            model = data.get('model') or (data.get('selectedModel') or '')
            if isinstance(model, str) and model.strip():
                return model.strip()
    return ''


_READERS = {'codex': _codex, 'claude': _claude, 'gemini': _gemini}


def hint_for(source: str) -> str:
    """Modelo preferido da CLI, ou '' quando não houver configuração legível."""
    reader = _READERS.get(str(source or '').strip().lower())
    if reader is None:
        return ''
    try:
        return reader()
    except Exception:      # noqa: BLE001 - conveniência, nunca derruba a criação
        return ''
