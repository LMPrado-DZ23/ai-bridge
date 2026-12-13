"""Autenticação do proxy local — R1.

Loopback não é autorização: qualquer processo da máquina (ou uma página aberta no
navegador, via DNS rebinding) alcança `127.0.0.1`. Este módulo exige credencial de
cliente e mantém as credenciais do AI Bridge separadas das credenciais dos provedores
de inferência.

Desenho:

* token é gerado com `secrets.token_urlsafe` e mostrado **uma vez**;
* o disco guarda apenas `sha256(salt + token)`, nunca o token;
* comparação em tempo constante (`hmac.compare_digest`);
* cada token tem nome, escopos, validade opcional, revogação e último uso;
* rate limit por token e proteção a replay por `X-Bridge-Nonce`;
* auditoria registra nome do token e motivo, nunca o segredo.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path

TOKEN_PREFIX = 'ab_'
TOKENS_ENV = 'AI_BRIDGE_TOKENS_FILE'
RATE_LIMIT_ENV = 'AI_BRIDGE_RATE_LIMIT'
DEFAULT_RATE_LIMIT = 240          # requisições por minuto por token
RATE_WINDOW_SECONDS = 60.0
NONCE_TTL_SECONDS = 300.0
SCHEMA = 'ai_bridge.auth/v1'

# Escopos por rota: o que o cliente pode fazer com aquele token.
SCOPES = ('inference', 'models:read', 'results:read', 'admin')
ROUTE_SCOPES = {
    '/v1/results': 'results:read',
    '/v1/messages': 'inference',
    '/v1/chat/completions': 'inference',
    '/v1/responses': 'inference',
    '/v1/models': 'models:read',
    '/v1/codex-models': 'models:read',
}
# Rotas que respondem sem token: sonda de saúde e callback OAuth (usa `state` próprio).
OPEN_PATHS = ('/health', '/oauth/callback')

_LOCK = threading.Lock()
_RATE: dict[str, list[float]] = {}
_NONCES: dict[str, float] = {}


class AuthError(RuntimeError):
    """Falha de autenticação com motivo estável (para o 401/429)."""

    def __init__(self, reason: str, message: str, status: int = 401):
        super().__init__(message)
        self.reason = reason
        self.status = status


def tokens_file() -> Path:
    override = os.environ.get(TOKENS_ENV)
    if override:
        return Path(override)
    from . import config

    try:
        base = config._config_file().parent
    except Exception:      # noqa: BLE001 - mantém o comportamento anterior
        base = config.CONFIG_DIR
    return base / 'proxy-tokens.json'


def _salt_bytes(salt: str) -> bytes:
    return salt.encode('utf-8')


def _digest(salt: str, token: str) -> str:
    return hashlib.sha256(_salt_bytes(salt) + token.encode('utf-8')).hexdigest()


@contextmanager
def _file_lock():
    """Serialize token-store transactions across proxy/CLI processes."""
    path = tokens_file().with_name('proxy-tokens.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name == 'nt':
            import msvcrt
            if os.fstat(fd).st_size == 0:
                os.write(fd, b'0')
                os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == 'nt':
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _read() -> dict:
    path = tokens_file()
    try:
        data = json.loads(path.read_text('utf-8'))
    except (OSError, ValueError):
        return {'schema': SCHEMA, 'tokens': [], '_corrupt': path.exists()}
    if not isinstance(data, dict) or not isinstance(data.get('tokens'), list):
        return {'schema': SCHEMA, 'tokens': [], '_corrupt': True}
    return data


def _write(data: dict, *, reapply_acl: bool = True) -> None:
    path = tokens_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    text = json.dumps(data, indent=2, sort_keys=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if reapply_acl:
            # No Windows o chmod não restringe; a restrição real é por ACL (fs_security).
            # Reaplicar a cada gravação custava um `icacls` (spawn) por request.
            from . import fs_security

            fs_security.restrict_to_owner(path)


def _public(record: dict) -> dict:
    """Versão do registro sem o hash — é o que a UI e o CLI podem mostrar."""
    return {key: value for key, value in record.items() if key != 'hash'}


def _new_token(name: str, scopes=None, expires_at: float | None = None,
               note: str = '') -> tuple[str, dict]:
    """Monta um token sem I/O; o chamador deve estar sob o lock do cofre."""
    clean = str(name or '').strip()[:40]
    if not clean:
        raise ValueError('token precisa de um nome')
    pedidos = list(scopes or ('inference', 'models:read'))
    invalidos = [item for item in pedidos if item not in SCOPES]
    if invalidos:
        raise ValueError(f'escopo inválido: {invalidos} (aceitos: {", ".join(SCOPES)})')
    secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
    salt = secrets.token_hex(16)
    record = {
        'id': secrets.token_hex(8),
        'name': clean,
        'scopes': pedidos,
        'salt': salt,
        'hash': _digest(salt, secret),
        'created_at': time.time(),
        'expires_at': float(expires_at) if expires_at else None,
        'revoked_at': None,
        'last_used_at': None,
        'note': str(note or '')[:120],
    }
    return secret, record


def _append_token(data: dict, name: str, scopes=None, expires_at: float | None = None,
                  note: str = '') -> dict:
    """Anexa um token a um snapshot já bloqueado e grava-o atomicamente."""
    if data.get('_corrupt'):
        raise RuntimeError('cofre de tokens inválido; restaure ou remova-o explicitamente')
    secret, record = _new_token(name, scopes, expires_at, note)
    data.pop('_corrupt', None)
    data['schema'] = SCHEMA
    data['tokens'].append(record)
    _write(data)
    return {'secret': secret, 'token': _public(record)}


def create(name: str, scopes=None, expires_at: float | None = None,
           note: str = '') -> dict:
    """Cria um token e devolve o segredo UMA vez, junto do registro público."""
    with _LOCK, _file_lock():
        data = _read()
        return _append_token(data, name, scopes, expires_at, note)


def listing() -> list[dict]:
    """Todos os tokens, sem segredo e com estado calculado."""
    agora = time.time()
    out = []
    for record in _read().get('tokens') or []:
        item = _public(record)
        if record.get('revoked_at'):
            item['state'] = 'revoked'
        elif record.get('expires_at') and record['expires_at'] <= agora:
            item['state'] = 'expired'
        else:
            item['state'] = 'active'
        out.append(item)
    return out


def revoke(name_or_id: str) -> bool:
    """Revoga por nome ou id. Devolve False quando não encontra."""
    alvo = str(name_or_id or '').strip()
    with _LOCK, _file_lock():
        data = _read()
        mudou = False
        for record in data.get('tokens') or []:
            if record.get('revoked_at'):
                continue
            if record.get('id') == alvo or record.get('name') == alvo:
                record['revoked_at'] = time.time()
                mudou = True
        if mudou:
            _write(data)
    return mudou


def rotate(name: str, scopes=None) -> dict:
    """Revoga o token antigo e cria outro com o mesmo nome."""
    atual = next((item for item in listing()
                  if item['name'] == str(name).strip() and item['state'] == 'active'), None)
    revoke(name)
    return create(name, scopes or (atual or {}).get('scopes') or None)


def _find_by_secret(token: str) -> dict | None:
    for record in _read().get('tokens') or []:
        salt = record.get('salt') or ''
        if hmac.compare_digest(record.get('hash') or '', _digest(salt, token)):
            return record
    return None


def extract_token(headers) -> str:
    """Aceita os cabeçalhos que os clientes suportados já enviam.

    Claude Code manda `x-api-key`; Codex e clientes OpenAI mandam
    `Authorization: Bearer`; a UI e integrações usam `X-Bridge-Token`.
    """
    direct = (headers.get('X-Bridge-Token') or '').strip()
    if direct:
        return direct
    auth = (headers.get('Authorization') or '').strip()
    if auth.lower().startswith('bearer '):
        return auth[7:].strip()
    key = (headers.get('x-api-key') or '').strip()
    if key:
        return key
    return ''


def _rate_limit(token_id: str) -> None:
    raw_limit = os.environ.get(RATE_LIMIT_ENV)
    try:
        limite = int(raw_limit) if raw_limit else DEFAULT_RATE_LIMIT
    except (TypeError, ValueError):
        limite = DEFAULT_RATE_LIMIT
    if limite < 1:
        limite = DEFAULT_RATE_LIMIT
    agora = time.time()
    with _LOCK:
        janela = [ts for ts in _RATE.get(token_id, []) if agora - ts < RATE_WINDOW_SECONDS]
        if len(janela) >= limite:
            _RATE[token_id] = janela
            raise AuthError('rate_limited',
                            f'limite de {limite} requisições por minuto excedido', status=429)
        janela.append(agora)
        _RATE[token_id] = janela


def _audit(reason: str, token_name: str = '', extra: dict | None = None) -> None:
    """Registra rejeição/uso no eventlog: nome do token e motivo, nunca o segredo."""
    from . import eventlog

    registro = {'kind': 'proxy_auth', 'reason': reason,
                'token_name': token_name or '-'}
    if extra:
        registro.update({chave: valor for chave, valor in extra.items()
                         if chave not in ('token', 'secret', 'authorization',
                                          'token_name')})
    try:
        eventlog.append(registro)
    except Exception:      # noqa: BLE001 - auditoria não pode derrubar autenticação
        pass


def _check_nonce(headers, token_id: str = '') -> None:
    nonce = (headers.get('X-Bridge-Nonce') or '').strip()
    if not nonce:
        return
    agora = time.time()
    with _LOCK:
        vencidos = [k for k, ts in _NONCES.items() if agora - ts > NONCE_TTL_SECONDS]
        for chave in vencidos:
            _NONCES.pop(chave, None)
        key = f'{token_id}:{nonce}'
        if key in _NONCES:
            raise AuthError('replay', 'nonce repetido', status=401)
        _NONCES[key] = agora


def scope_for_path(path: str) -> str:
    for rota, escopo in ROUTE_SCOPES.items():
        if path == rota or path.startswith(rota + '/'):
            return escopo
    return 'inference'


def authenticate(headers, path: str) -> dict | None:
    """Autentica a requisição. Devolve o registro público ou levanta AuthError."""
    if path in OPEN_PATHS:
        return None
    token = extract_token(headers)
    if not token:
        raise AuthError('missing',
                        'credencial ausente: envie o token do AI Bridge em '
                        'X-Bridge-Token, Authorization: Bearer ou x-api-key')
    record = _find_by_secret(token)
    if record is None:
        _audit('invalid')
        raise AuthError('invalid', 'credencial inválida')
    if record.get('revoked_at'):
        _audit('revoked', record.get('name', ''))
        raise AuthError('revoked', 'credencial revogada')
    expires = record.get('expires_at')
    if expires and float(expires) <= time.time():
        _audit('expired', record.get('name', ''))
        raise AuthError('expired', 'credencial expirada')
    necessario = scope_for_path(path)
    if necessario not in (record.get('scopes') or []):
        _audit('insufficient_scope', record.get('name', ''), {'scope': necessario})
        raise AuthError('insufficient_scope',
                        f'credencial sem escopo {necessario!r}', status=403)
    _rate_limit(record['id'])
    _check_nonce(headers, record['id'])
    _touch(record['id'])
    return _public(record)


TOUCH_INTERVAL_SECONDS = 60.0
_TOUCH: dict[str, float] = {}


def _touch(token_id: str) -> None:
    """Atualiza `last_used_at` no máximo uma vez por minuto por token.

    Antes, cada request autenticado reescrevia o cofre inteiro (read+write+replace) e
    reaplicava ACL via `icacls` **dentro do lock global** — 80-130 ms por request e fila
    entre requisições concorrentes.
    """
    agora = time.time()
    with _LOCK, _file_lock():
        ultimo = _TOUCH.get(token_id) or 0.0
        if agora - ultimo < TOUCH_INTERVAL_SECONDS:
            return
        _TOUCH[token_id] = agora
        data = _read()
        for record in data.get('tokens') or []:
            if record.get('id') == token_id:
                record['last_used_at'] = agora
                _write(data, reapply_acl=False)
                return


def status() -> dict:
    """Resumo para a UI e o CLI: quantos tokens, quantos ativos, exigência ligada."""
    itens = listing()
    ativos = [item for item in itens if item['state'] == 'active']
    return {
        'ok': True,
        'schema': SCHEMA,
        'enforced': enforced(),
        'tokens': itens,
        'counts': {'total': len(itens), 'active': len(ativos),
                   'revoked': len(itens) - len(ativos)},
        'file': str(tokens_file()),
        'scopes': list(SCOPES),
    }


def enforced() -> bool:
    """Autenticação é exigida sempre que existir ao menos um token ativo.

    Instalação nova (nenhum token) recebe um token `default` no primeiro start do
    proxy — ver `ensure_bootstrap()`. Não existe modo "sem autenticação" com token
    criado: isso seria bypass.
    """
    # Qualquer registro (mesmo revogado/expirado) significa "já inicializado": sem isso,
    # revogar todos os tokens fazia o próximo start semear um `default` com todos os
    # escopos, desfazendo o lockdown sem o dono pedir.
    data = _read()
    return bool(data.get('_corrupt') or data.get('tokens'))


def ensure_bootstrap() -> dict | None:
    """Cria o primeiro token apenas em instalação nova; devolve o segredo uma vez.

    Instalação com tokens (todos revogados, por exemplo) **não** é reinstalada: o
    proprietário teve uma intenção ao revogar, e semear outro token a desfaria.
    """
    # O teste e a criação precisam compartilhar a mesma transação do cofre. Sem
    # isso, duas instâncias que iniciam juntas criam tokens default órfãos e só
    # uma delas deixa o segredo correspondente em proxy-token.txt.
    with _LOCK, _file_lock():
        data = _read()
        if data.get('_corrupt') or data.get('tokens'):
            return None
        criado = _append_token(
            data, 'default', scopes=list(SCOPES),
            note='criado automaticamente no primeiro start do proxy')
        destino = tokens_file().parent / 'proxy-token.txt'
        from . import fs_security

        try:
            fd = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(criado['secret'] + '\n')
        except OSError:
            return criado
        restricao = fs_security.restrict_to_owner(destino)
        if not restricao.get('ok'):
            # Não deixa o segredo em arquivo que qualquer usuário lê.
            try:
                destino.unlink()
            except OSError:
                pass
            criado['secret_file'] = ''
            criado['secret_file_error'] = restricao.get('error') or 'restrição falhou'
        else:
            criado['secret_file'] = str(destino)
        return criado


# ── tokens de cliente (usados pelos destinos: Claude Code, Desktop, Codex) ───

CLIENT_DIR_NAME = 'client-tokens'


def client_dir() -> Path:
    """Pasta dos segredos de cliente, seguindo o mesmo redirecionamento do config.

    `AI_BRIDGE_CONFIG` move o config.json; o cofre de clientes tem de acompanhar,
    senão um ambiente isolado (teste, venv descartável) escreveria no home real.
    """
    from . import config

    base = config.CONFIG_DIR
    try:
        base = config._config_file().parent
    except Exception:      # noqa: BLE001 - mantém o comportamento anterior
        pass
    return base / CLIENT_DIR_NAME


def _client_file(name: str) -> Path:
    seguro = ''.join(ch for ch in str(name or '') if ch.isalnum() or ch in '-_')[:40]
    if not seguro:
        raise ValueError('nome de cliente inválido')
    return client_dir() / f'{seguro}.token'


def client_token(name: str, scopes=None) -> str:
    """Token estável de um cliente, com o segredo em arquivo 0600.

    O cofre guarda só o hash; o destino (Claude Code, Desktop, Codex) precisa do
    valor em claro para enviar no cabeçalho. Esse valor fica em
    `~/.ai-bridge/client-tokens/<cliente>.token`, nunca em log.
    """
    caminho = _client_file(name)
    if caminho.is_file():
        try:
            atual = caminho.read_text(encoding='utf-8').strip()
        except OSError:
            atual = ''
        if atual:
            record = _find_by_secret(atual)
            if record and not record.get('revoked_at') and (
                    not record.get('expires_at') or float(record['expires_at']) > time.time()):
                return atual
    criado = create(name, scopes=scopes or ('inference',),
                    note='token de destino gerenciado pelo AI Bridge')
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
        handle.write(criado['secret'] + '\n')
    from . import fs_security

    restricao = fs_security.restrict_to_owner(caminho)
    if not restricao.get('ok'):
        # Sem permissão restrita o segredo não pode ficar no disco.
        try:
            caminho.unlink()
        except OSError:
            pass
        revoke(name)
        raise RuntimeError('não foi possível restringir o segredo ao dono do arquivo: '
                           + str(restricao.get('error') or 'motivo desconhecido'))
    return criado['secret']


def revoke_client_token(name: str) -> bool:
    """Revoga o token do cliente e apaga o arquivo do segredo."""
    caminho = _client_file(name)
    revogado = revoke(name)
    try:
        caminho.unlink()
    except OSError:
        pass
    return revogado
