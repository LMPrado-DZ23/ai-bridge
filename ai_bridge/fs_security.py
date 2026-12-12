"""Permissão de arquivo restrita ao dono — base para guardar segredo.

`os.chmod(path, 0o600)` **não** restringe nada no Windows: só alterna o atributo
"somente leitura". Medido em 2026-12-01 neste host: um arquivo criado com `os.open(..., 0o600)`
continuava legível por `BUILTIN\\Usuários` e por `CodexSandboxUsers` (ACL herdada).

Este módulo aplica a restrição de verdade por sistema e **verifica** o resultado:

* POSIX: `chmod 0600`;
* Windows: `icacls <arquivo> /inheritance:r /grant:r "<DONO>:F"`, que remove a herança e
  deixa só o dono (mais o rótulo obrigatório, que não é permissão de leitura).

Nenhum segredo é impresso: só o caminho e a contagem de entradas.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

SCHEMA = 'ai_bridge.fs_security/v1'
_ICACLS_TIMEOUT = 30
# Capture the host platform once.  Reading ``sys.platform`` at call time makes
# one test that emulates another module's platform mutate the process-wide
# ``sys`` object and accidentally change secret handling elsewhere.
_PLATFORM = sys.platform


def _owner() -> str:
    dominio = os.environ.get('USERDOMAIN') or ''
    usuario = os.environ.get('USERNAME') or os.environ.get('USER') or ''
    if dominio and usuario:
        return f'{dominio}\\{usuario}'
    return usuario


def _run(comando: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(comando, capture_output=True, text=True,
                              timeout=_ICACLS_TIMEOUT, encoding='utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f'{type(exc).__name__}: {exc}'
    return proc.returncode, (proc.stdout or '') + (proc.stderr or '')


def _aces(texto: str) -> list[str]:
    """Entradas de ACL no formato do icacls, ignorando o rótulo obrigatório."""
    linhas = []
    for linha in texto.splitlines():
        bruta = linha.strip()
        if ':' not in bruta or bruta.startswith('arquivo') or bruta.startswith('Processados'):
            continue
        if '(I)(NW)' in bruta or 'Obrigat' in bruta or 'Mandatory' in bruta:
            continue
        if '\\' not in bruta and ':(F)' not in bruta:
            continue
        linhas.append(bruta)
    return linhas


def _use_icacls() -> bool:
    """Windows **com** icacls disponível.

    Windows sem icacls no PATH falha fechado; POSIX usa chmod.
    """
    if _PLATFORM != 'win32':
        return False
    try:
        return bool(shutil.which('icacls'))
    except Exception:      # noqa: BLE001
        # Ambiente sem PATH (ou PATHEXT) quebra a busca no Windows; sem icacls
        # garantido, o caminho seguro é chmod.
        return False


def restrict_to_owner(caminho: str | Path) -> dict:
    """Aplica a restrição e devolve como ela foi feita (sem expor conteúdo)."""
    alvo = Path(caminho)
    if not alvo.exists():
        return {'ok': False, 'schema': SCHEMA, 'error': f'{alvo} não existe'}
    if _PLATFORM == 'win32' and not _use_icacls():
        return {'ok': False, 'schema': SCHEMA, 'method': 'unavailable',
                'error': 'icacls indisponível; não é possível garantir ACL exclusiva no Windows'}
    if _use_icacls():
        dono = _owner()
        if not dono:
            return {'ok': False, 'schema': SCHEMA, 'error': 'não foi possível descobrir o dono'}
        codigo, saida = _run(['icacls', str(alvo), '/inheritance:r',
                              '/grant:r', f'{dono}:F'])
        if codigo != 0:
            return {'ok': False, 'schema': SCHEMA, 'method': 'icacls',
                    'error': saida.strip()[:200]}
        return {'ok': True, 'schema': SCHEMA, 'method': 'icacls', 'owner': dono}
    try:
        os.chmod(alvo, 0o600)
    except OSError as exc:
        return {'ok': False, 'schema': SCHEMA, 'method': 'chmod', 'error': str(exc)}
    return {'ok': True, 'schema': SCHEMA, 'method': 'chmod', 'mode': '0600'}


def owner_only(caminho: str | Path) -> dict:
    """Confere se só o dono tem acesso. Devolve as entradas encontradas."""
    alvo = Path(caminho)
    if not alvo.exists():
        return {'ok': False, 'schema': SCHEMA, 'error': 'arquivo ausente'}
    if _PLATFORM == 'win32' and not _use_icacls():
        return {'ok': False, 'schema': SCHEMA, 'method': 'unavailable',
                'error': 'icacls indisponível; ACL não verificável no Windows'}
    if not _use_icacls():
        modo = alvo.stat().st_mode & 0o777
        return {'ok': modo & 0o077 == 0, 'schema': SCHEMA, 'method': 'mode',
                'mode': oct(modo)}
    codigo, saida = _run(['icacls', str(alvo)])
    if codigo != 0:
        return {'ok': False, 'schema': SCHEMA, 'method': 'icacls',
                'error': saida.strip()[:200]}
    entradas = _aces(saida)
    dono = _owner().lower()
    so_dono = bool(entradas) and all(dono and dono in entrada.lower() for entrada in entradas)
    return {'ok': so_dono, 'schema': SCHEMA, 'method': 'icacls',
            'entries': len(entradas), 'owner': _owner()}
