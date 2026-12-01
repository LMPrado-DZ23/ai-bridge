"""Context exchange portátil (F5): handoff entre agentes com redaction e hash.

O V4 exige um "formato portátil versionado contendo objetivo, decisões, base SHA,
arquivos autorizados, diff, testes, pendências e referências; limite de tamanho,
hash, validação, redaction e consentimento de destino".

Regras aplicadas aqui:

* **não copia sessão nem histórico privado** — só os campos declarados;
* **redaction** de credenciais antes de qualquer serialização (o handoff viaja
  para outro agente, possivelmente em outro destino);
* **limite de tamanho** com truncamento explícito do diff (nunca silencioso);
* **hash** do conteúdo canônico para o receptor verificar integridade;
* **consentimento de destino**: o payload só recebe o destino pedido quando o
  chamador passa `consent=True`, e o destino precisa estar na lista permitida.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 'ai_bridge.handoff/v1'
MAX_BYTES = 256 * 1024
MAX_DIFF_BYTES = 128 * 1024
MAX_LIST_ITEMS = 100

_REQUIRED = ('schema', 'objective', 'base_sha', 'diff', 'created_at', 'sha256')

# Ordem importa: padrões mais específicos primeiro.
_SECRET_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----',
                re.S), '[REDACTED:private-key]'),
    (re.compile(r'sk-ant-[A-Za-z0-9_\-]{16,}'), '[REDACTED:anthropic-key]'),
    (re.compile(r'sk-[A-Za-z0-9_\-]{16,}'), '[REDACTED:api-key]'),
    (re.compile(r'gh[pousr]_[A-Za-z0-9]{20,}'), '[REDACTED:github-token]'),
    (re.compile(r'AKIA[0-9A-Z]{16}'), '[REDACTED:aws-key]'),
    (re.compile(r'(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}'), 'Bearer [REDACTED]'),
    (re.compile(r'(?i)("?(?:api[_-]?key|access[_-]?token|refresh[_-]?token|token|secret|password|passwd)"?\s*[:=]\s*)"[^"\n]{8,}"'),
     r'\1"[REDACTED]"'),
    (re.compile(r'(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|token|secret|password|passwd)\b\s*[:=]\s*[^\s"\',}]{8,}'),
     r'\1=[REDACTED]'),
    # Quantificadores limitados: com `*`/`+` ilimitados sobre uma sequência
    # longa de letras o motor faz backtracking quadrático (medido: >4 min
    # num blob de 256 KB).
    (re.compile(r'([a-z][a-z0-9+.\-]{0,31}://)[^/\s:@]{1,128}:[^/\s@]{1,128}@', re.I),
     r'\1[REDACTED]@'),
)


def redact(text: str) -> str:
    """Remove credenciais conhecidas. Não tenta ser exaustivo — é uma barreira."""
    if not isinstance(text, str) or not text:
        return text
    cleaned = text
    for pattern, replacement in _SECRET_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def _redact_paths(text: str) -> str:
    """Troca o home do usuário por `~` (o handoff não deve carregar PII de caminho)."""
    home = str(Path.home())
    if home and home in text:
        return text.replace(home, '~')
    return text


def _clean(value):
    if isinstance(value, str):
        return _redact_paths(redact(value))
    if isinstance(value, list):
        return [_clean(item) for item in value[:MAX_LIST_ITEMS]]
    if isinstance(value, dict):
        return {str(key): _clean(item) for key, item in value.items()}
    return value


def _git(workspace: Path, *args: str, timeout: float = 20.0) -> str:
    """Roda git sem shell. Falha de git degrada para vazio, nunca inventa dado."""
    executable = 'git'
    try:
        completed = subprocess.run(
            [executable, '-C', str(workspace), *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=timeout, shell=False, errors='replace')
    except (OSError, subprocess.SubprocessError):
        return ''
    if completed.returncode != 0:
        return ''
    return completed.stdout or ''


def base_sha(workspace) -> str:
    return _git(Path(workspace), 'rev-parse', 'HEAD').strip()


def working_diff(workspace, allowed_files=()) -> str:
    """Diff do working tree; se `allowed_files` for dado, restringe a eles."""
    args = ['diff', '--no-color', '--']
    if allowed_files:
        args.extend(str(name) for name in allowed_files)
    return _git(Path(workspace), *args)


def canonical(payload: dict) -> bytes:
    """Bytes canônicos para o hash (ordem estável, sem ASCII-escaping)."""
    body = {key: value for key, value in payload.items() if key != 'sha256'}
    return json.dumps(body, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':')).encode('utf-8')


def digest(payload: dict) -> str:
    return hashlib.sha256(canonical(payload)).hexdigest()


def build(objective: str, workspace, *, decisions=(), pending=(), references=(),
          tests=(), allowed_files=(), include_diff=True) -> dict:
    """Monta o handoff. Tudo passa por redaction antes de sair."""
    workspace = Path(workspace)
    if not str(objective).strip():
        raise ValueError('objetivo vazio')

    diff = working_diff(workspace, allowed_files) if include_diff else ''
    truncated = False
    if len(diff.encode('utf-8')) > MAX_DIFF_BYTES:
        diff = diff.encode('utf-8')[:MAX_DIFF_BYTES].decode('utf-8', 'ignore')
        truncated = True

    payload = {
        'schema': SCHEMA,
        'objective': str(objective),
        'base_sha': base_sha(workspace),
        'allowed_files': list(allowed_files),
        'decisions': list(decisions),
        'pending': list(pending),
        'references': list(references),
        'tests': list(tests),
        'diff': diff,
        'diff_truncated': truncated,
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'destination': '',
    }
    payload = _clean(payload)
    payload['sha256'] = digest(payload)

    size = len(json.dumps(payload, ensure_ascii=False).encode('utf-8'))
    if size > MAX_BYTES:
        raise ValueError(f'handoff acima do limite: {size} bytes > {MAX_BYTES}')
    return payload


def validate(payload) -> dict:
    """Valida schema, campos e hash. Devolve o payload ou levanta ValueError."""
    if not isinstance(payload, dict):
        raise ValueError('handoff precisa ser um objeto')
    missing = [key for key in _REQUIRED if key not in payload]
    if missing:
        raise ValueError(f'campos obrigatórios ausentes: {missing}')
    if payload.get('schema') != SCHEMA:
        raise ValueError(f"schema inesperado: {payload.get('schema')!r}")
    if not str(payload.get('objective') or '').strip():
        raise ValueError('objetivo vazio')
    size = len(json.dumps(payload, ensure_ascii=False).encode('utf-8'))
    if size > MAX_BYTES:
        raise ValueError(f'handoff acima do limite: {size} bytes > {MAX_BYTES}')
    expected = digest(payload)
    if str(payload.get('sha256') or '') != expected:
        raise ValueError('hash não confere: o handoff foi alterado')
    if redact(json.dumps(payload, ensure_ascii=False)) != json.dumps(payload, ensure_ascii=False):
        raise ValueError('handoff contém credencial: passe pelo build/redact antes')
    return payload


def for_destination(payload: dict, destination: str, *, consent: bool = False,
                    allowed=()) -> dict:
    """Marca o destino só com consentimento explícito e dentro da lista."""
    destination = str(destination or '').strip()
    if not destination:
        raise ValueError('destino vazio')
    if consent is not True:
        raise PermissionError('envio para outro destino exige consentimento explícito')
    if allowed and destination not in {str(item) for item in allowed}:
        raise PermissionError(f'destino não autorizado: {destination}')
    copy = dict(payload)
    copy['destination'] = _clean(destination)
    copy['sha256'] = digest(copy)
    return copy


def to_json(payload: dict) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True)


def from_json(text: str) -> dict:
    return validate(json.loads(text))


def summary(payload: dict) -> dict:
    """Resumo para log/UI — nunca inclui o diff."""
    return {
        'schema': payload.get('schema'),
        'objective': payload.get('objective', ''),
        'base_sha': payload.get('base_sha', ''),
        'files': len(payload.get('allowed_files') or []),
        'decisions': len(payload.get('decisions') or []),
        'pending': len(payload.get('pending') or []),
        'diff_bytes': len(str(payload.get('diff') or '').encode('utf-8')),
        'diff_truncated': bool(payload.get('diff_truncated')),
        'destination': payload.get('destination', ''),
        'sha256': payload.get('sha256', ''),
        'size_bytes': len(json.dumps(payload, ensure_ascii=False).encode('utf-8')),
    }


def handoff_path(root=None) -> Path:
    base = Path(root) if root else Path(os.environ.get(
        'AI_BRIDGE_HANDOFF_DIR', str(Path.home() / '.ai-bridge' / 'handoffs')))
    return base
