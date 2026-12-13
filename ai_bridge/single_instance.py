"""Instância única: abrir o app de novo reaproveita a que já está rodando.

Sem isso, cada `entry.py` sobe outro servidor de UI em outra porta, com outro
token — duas janelas, dois bancos abertos, confusão para o usuário e escrita
concorrente na configuração.

O arquivo de runtime fica em `~/.ai-bridge/runtime.json` com modo `0600` e guarda
`pid`, `porta`, `token` e `modo`. Ao iniciar:

* se o arquivo aponta para um processo **vivo** e o `/healthz` responde, a URL é
  reaproveitada e o novo processo só abre o navegador e sai;
* caso contrário (arquivo órfão, processo morto, porta ocupada por outro programa)
  o arquivo é substituído pelo da instância atual.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

STATE_NAME = 'runtime.json'
PROBE_TIMEOUT = 1.5


def state_path(root: Path | None = None) -> Path:
    override = os.environ.get('AI_BRIDGE_RUNTIME_FILE')
    if override:
        return Path(override)
    base = Path(root) if root else Path.home() / '.ai-bridge'
    return base / STATE_NAME


# Sem proxy: em Windows com proxy de sistema, 127.0.0.1 pode ser roteado para ele
# e a sondagem falha mesmo com o servidor de pé.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _health(port: int, host: str = '127.0.0.1') -> dict | None:
    """Lê /healthz da instância: devolve o JSON ou None se não houver ninguém."""
    url = f'http://{host}:{port}/healthz'
    try:
        with _OPENER.open(url, timeout=PROBE_TIMEOUT) as response:
            payload = json.loads(response.read().decode('utf-8', 'replace'))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) and payload.get('ok') else None


def read_state(path: Path | None = None) -> dict | None:
    target = path or state_path()
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_state(*, port: int, token: str, mode: str = 'browser',
                path: Path | None = None) -> Path:
    target = path or state_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    from . import fs_security

    if sys.platform == 'win32':
        restricao_dir = fs_security.restrict_to_owner(target.parent)
        if not restricao_dir.get('ok'):
            raise RuntimeError('não foi possível restringir o diretório de estado ao dono: '
                               + str(restricao_dir.get('error') or 'motivo desconhecido'))
    payload = json.dumps({
        'pid': os.getpid(),
        'port': int(port),
        'token': token,
        'mode': mode,
        'started_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
    }, indent=2)
    temp = target.with_name(target.name + '.tmp')
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                         | getattr(os, 'O_BINARY', 0), 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
        handle.write(payload)
    restricao = fs_security.restrict_to_owner(temp)
    if not restricao.get('ok'):
        temp.unlink(missing_ok=True)
        raise RuntimeError('não foi possível restringir o estado ao dono: '
                           + str(restricao.get('error') or 'motivo desconhecido'))
    temp.replace(target)
    return target


def clear_state(path: Path | None = None) -> None:
    """Remove o arquivo só se ele for desta instância."""
    target = path or state_path()
    data = read_state(target)
    if data and int(data.get('pid') or 0) == os.getpid():
        target.unlink(missing_ok=True)


def url_of(state: dict) -> str:
    return f"http://127.0.0.1:{int(state['port'])}/?t={state['token']}"


def adopt_existing(path: Path | None = None) -> str | None:
    """Devolve a URL de uma instância viva, ou None se não houver.

    A confirmação vem do próprio servidor: `/healthz` informa o `pid` de quem
    responde e ele precisa ser o mesmo do `runtime.json`. Assim não dependemos de
    inspecionar processos (no Windows `os.kill(pid, 0)` mata o processo, e
    `OpenProcess` pode ser negado por token restrito).
    """
    data = read_state(path)
    if not data:
        return None
    if not data.get('token') or not data.get('port'):
        return None
    try:
        port = int(data['port'])
        pid = int(data.get('pid') or 0)
    except (TypeError, ValueError):
        return None
    healthy = _health(port)
    if not healthy:
        return None
    if int(healthy.get('pid') or 0) != pid:
        return None
    return url_of(data)
