"""Durable, redacted execution-goal state (Goal Master V4 F1)."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

SCHEMA = 'ai_bridge.goal/v1'
ENV = 'AI_BRIDGE_GOAL_FILE'
MAX_OBJECTIVE = 4000
MAX_ITEMS = 100
TERMINAL = frozenset({'succeeded', 'failed', 'cancelled'})


def default_path() -> Path:
    return Path(os.environ.get(ENV, str(Path.home() / '.ai-bridge' / 'goal.json')))


def _clean_text(value, limit=4000):
    text = str(value or '').strip()
    from .context_exchange import redact
    cleaned = redact(text)
    if cleaned != text or any(marker in text.lower() for marker in (
            'api_key=', 'api_key:', 'token=', 'token:', 'password=', 'password:',
            'authorization:', 'bearer ')):
        raise ValueError('metadado de objetivo contém campo sensível')
    return cleaned[:limit]


def _digest(payload: dict) -> str:
    body = {key: value for key, value in payload.items() if key != 'sha256'}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()


def _atomic_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.goal-', dir=str(path.parent))
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps(payload, indent=2, ensure_ascii=False))
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        temporary.replace(path)
        try:
            directory_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


@contextmanager
def _file_lock(path: Path):
    """Serialize checkpoint read/compare/write across desktop instances."""
    lock_path = path.with_suffix(path.suffix + '.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, 'a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            handle.write(b'0')
            handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


class GoalStore:
    """Small atomic JSON store for one active goal per isolated profile."""

    def __init__(self, path=None):
        self.path = Path(path or default_path())

    def load(self):
        if not self.path.exists():
            return None
        try:
            payload = json.loads(self.path.read_text('utf-8'))
        except (OSError, ValueError) as exc:
            raise ValueError(f'goal inválido: {exc}') from exc
        self.validate(payload)
        return payload

    @staticmethod
    def validate(payload):
        if not isinstance(payload, dict) or payload.get('schema') != SCHEMA:
            raise ValueError('schema de goal inesperado')
        required = ('goal_id', 'objective', 'phase', 'status', 'checkpoint_seq', 'sha256')
        missing = [key for key in required if key not in payload]
        if missing:
            raise ValueError(f'campos ausentes no goal: {missing}')
        if not str(payload.get('objective') or '').strip():
            raise ValueError('objetivo vazio')
        if int(payload.get('checkpoint_seq', -1)) < 0:
            raise ValueError('checkpoint_seq inválido')
        if payload.get('status') not in {'active', *TERMINAL}:
            raise ValueError('status de goal inválido')
        if payload.get('sha256') != _digest(payload):
            raise ValueError('hash do goal não confere')
        checkpoint = payload.get('checkpoint')
        if not isinstance(checkpoint, dict):
            raise ValueError('checkpoint ausente ou inválido')
        checkpoint_body = {key: checkpoint.get(key, '') for key in ('stage', 'note')}
        expected_checkpoint = hashlib.sha256(
            json.dumps({**checkpoint_body, 'sha256': ''}, sort_keys=True,
                       ensure_ascii=False).encode('utf-8')).hexdigest()
        if checkpoint.get('sha256', '') != expected_checkpoint:
            raise ValueError('hash do checkpoint não confere')
        return payload

    def start(self, objective, *, phase='F1', authorized_files=()):
        objective = _clean_text(objective, MAX_OBJECTIVE)
        if not objective:
            raise ValueError('objetivo vazio')
        files = [_clean_text(item, 260) for item in list(authorized_files)[:MAX_ITEMS]]
        now = int(time.time())
        with _file_lock(self.path):
            existing = self.load()
            if existing is not None and existing.get('status') == 'active':
                raise ValueError('já existe um goal ativo')
            payload = {
                'schema': SCHEMA, 'goal_id': uuid.uuid4().hex,
                'objective': objective, 'phase': _clean_text(phase, 40) or 'F1',
                'status': 'active', 'authorized_files': files,
                'completed_stages': [], 'checkpoint_seq': 0,
                'checkpoint': {'stage': '', 'note': '', 'sha256': ''},
                'created_at': now, 'updated_at': now,
            }
            checkpoint = payload['checkpoint']
            checkpoint['sha256'] = hashlib.sha256(
                json.dumps(checkpoint, sort_keys=True, ensure_ascii=False).encode('utf-8')
            ).hexdigest()
            payload['sha256'] = _digest(payload)
            _atomic_write(self.path, payload)
        return payload

    def checkpoint(self, *, stage, note='', completed_stages=(), expected_seq=None):
        with _file_lock(self.path):
            current = self.load()
            if current is None:
                raise ValueError('nenhum goal ativo')
            if current['status'] != 'active':
                raise ValueError('goal já terminou')
            sequence = int(current['checkpoint_seq'])
            if expected_seq is not None and int(expected_seq) != sequence:
                raise ValueError(f'checkpoint obsoleto: esperado {sequence}')
            stage = _clean_text(stage, 80)
            note = _clean_text(note, 500)
            checkpoint = {'stage': stage, 'note': note, 'sha256': ''}
            checkpoint['sha256'] = hashlib.sha256(
                json.dumps(checkpoint, sort_keys=True, ensure_ascii=False).encode('utf-8')
            ).hexdigest()
            current.update({
                'phase': stage or current['phase'], 'completed_stages': [
                    _clean_text(item, 80) for item in list(completed_stages)[:MAX_ITEMS]],
                'checkpoint_seq': sequence + 1, 'checkpoint': checkpoint,
                'updated_at': int(time.time()),
            })
            current['sha256'] = _digest(current)
            _atomic_write(self.path, current)
        return current

    def finish(self, status):
        if status not in TERMINAL:
            raise ValueError('status terminal inválido')
        current = self.load()
        if current is None:
            raise ValueError('nenhum goal ativo')
        current['status'] = status
        current['updated_at'] = int(time.time())
        current['sha256'] = _digest(current)
        _atomic_write(self.path, current)
        return current
