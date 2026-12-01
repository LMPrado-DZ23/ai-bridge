"""Log de eventos do proxy com rotação.

Grava apenas metadados de requisição (rota, método, status, latência, provedor e
modelo). Nunca grava prompt, corpo de resposta, token, API key ou cookie.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

EVENTLOG_DIR_ENV = 'AI_BRIDGE_EVENTLOG_DIR'
LOG_NAME = 'events.jsonl'
MAX_BYTES = 1_000_000
KEEP_FILES = 3

# Campos aceitos. `reason`/`token_name`/`scope` vêm da auditoria de autenticação: nome do
# token e motivo, nunca o segredo (ver proxy_auth._audit).
FIELDS = ('ts', 'kind', 'path', 'method', 'status', 'ms', 'provider', 'model',
          'reason', 'token_name', 'scope')
_lock = threading.Lock()


def log_dir() -> Path:
    """Pasta dos eventos: env var (testes) ou a mesma base de configuração do app."""
    override = os.environ.get(EVENTLOG_DIR_ENV)
    if override:
        return Path(override)
    from . import config

    base = getattr(config, 'CONFIG_DIR', None) or (Path.home() / '.ai-bridge')
    return Path(base) / 'logs'


def _path(seq: int = 0) -> Path:
    return log_dir() / (LOG_NAME if seq == 0 else f'events.{seq}.jsonl')


def _rotate():
    # Mantém o arquivo atual + (KEEP_FILES - 1) backups.
    oldest = _path(KEEP_FILES - 1)
    if oldest.exists():
        oldest.unlink()
    for seq in range(KEEP_FILES - 2, 0, -1):
        source = _path(seq)
        if source.exists():
            source.replace(_path(seq + 1))
    if _path(0).exists():
        _path(0).replace(_path(1))


# Última falha de escrita: a requisição não pode quebrar, mas a tela precisa saber.
_LAST_ERROR: dict = {}


def last_error() -> dict:
    """Falha de gravação mais recente (vazio quando o log está gravando)."""
    return dict(_LAST_ERROR)


_PROBE: dict = {'at': 0.0, 'error': ''}
PROBE_TTL_SECONDS = 30.0


def _probe_writable() -> str:
    """Testa a gravação de verdade (mkdir + append) e devolve o erro, se houver.

    Esperar a primeira requisição falhar deixaria a tela dizendo "nenhum evento" para
    sempre quando o diretório não é gravável — foi o que aconteceu neste host.
    """
    now = time.time()
    if (now - _PROBE['at']) < PROBE_TTL_SECONDS:
        return _PROBE['error']
    error = ''
    try:
        log_dir().mkdir(parents=True, exist_ok=True)
        with _path(0).open('a', encoding='utf-8'):
            pass
    except OSError as exc:
        error = f'{type(exc).__name__}: {exc}'
    _PROBE.update({'at': now, 'error': error})
    return error


def status() -> dict:
    """Se o log é gravável agora — para a tela não ficar vazia sem explicação."""
    error = _LAST_ERROR.get('error', '') or _probe_writable()
    return {'dir': str(log_dir()), 'writable': not error, 'error': error}


def append(record: dict) -> None:
    """Acrescenta um evento saneado; falhas de I/O nunca derrubam a requisição."""
    clean = {key: record.get(key) for key in FIELDS}
    clean['ts'] = clean.get('ts') or time.time()
    line = json.dumps(clean, ensure_ascii=False)
    with _lock:
        try:
            log_dir().mkdir(parents=True, exist_ok=True)
            target = _path(0)
            if target.exists() and target.stat().st_size + len(line) > MAX_BYTES:
                _rotate()
            with target.open('a', encoding='utf-8') as fh:
                fh.write(line + '\n')
        except OSError as exc:
            _LAST_ERROR.update({'error': f'{type(exc).__name__}: {exc}',
                                'path': str(_path(0)), 'ts': time.time()})
            return
        else:
            _LAST_ERROR.clear()


def read_recent(limit: int = 200) -> list[dict]:
    """Últimos eventos do arquivo atual e dos backups, do mais novo ao mais antigo."""
    limit = max(1, min(int(limit), 1000))
    events: list[dict] = []
    for seq in range(KEEP_FILES):
        try:
            lines = _path(seq).read_text(encoding='utf-8').splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
            if len(events) >= limit:
                return events
    return events


def clear() -> None:
    with _lock:
        for seq in range(KEEP_FILES + 1):
            try:
                _path(seq).unlink()
            except OSError:
                pass
