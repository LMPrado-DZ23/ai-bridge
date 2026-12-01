"""Resultados de tarefa opcionais — R2.

Princípios (nesta ordem):

1. **Sem consentimento não há armazenamento.** Persistir é opt-in por job e pode ser
   desligado no config; desligado significa que nada é gravado, não que é gravado e
   escondido.
2. **O padrão é não persistir.** A saída de agente continua sendo efêmera.
3. **Segredo não entra.** Todo conteúdo passa por redação antes de ser gravado.
4. **Criptografia em repouso** com AES-GCM; a chave vive no cofre do SO (keyring) e,
   quando o keyring não está disponível, em arquivo 0600 — nunca junto do banco.
5. **Retenção e cota são limites duros**, verificados na gravação e na leitura.
6. **Nada de acesso implícito:** ler/excluir exige escopo `results:read` na API e o
   usuário do SO na CLI.
"""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from pathlib import Path

SCHEMA = 'ai_bridge.results/v1'
SCHEMA_VERSION = 1
RESULTS_ENV = 'AI_BRIDGE_RESULTS_DB'
KEY_ENV = 'AI_BRIDGE_RESULTS_KEY'

DEFAULT_SETTINGS = {
    'enabled': False,          # persistir resultado é opt-in
    'retention_days': 7,
    'max_bytes': 5 * 1024 * 1024,
    'max_item_bytes': 256 * 1024,
    'encrypt': True,
}


class ResultsError(RuntimeError):
    """Falha com motivo estável (para CLI/MCP mostrarem o que fazer)."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class ConsentRequired(ResultsError):
    pass


class QuotaExceeded(ResultsError):
    pass


class NotFound(ResultsError):
    pass


# ── caminhos e configuração ──────────────────────────────────────────────────

def _base_dir() -> Path:
    from . import config

    try:
        return config._config_file().parent
    except Exception:      # noqa: BLE001
        return config.CONFIG_DIR


def db_path() -> Path:
    override = os.environ.get(RESULTS_ENV)
    if override:
        return Path(override)
    return _base_dir() / 'results.db'


def _key_path() -> Path:
    override = os.environ.get(KEY_ENV)
    if override:
        return Path(override)
    return _base_dir() / 'results.key'


def settings() -> dict:
    """Configuração efetiva: defaults + bloco `results` do config.json."""
    from . import config

    atual = dict(DEFAULT_SETTINGS)
    try:
        bloco = (config.load().get('settings') or {}).get('results') or {}
    except Exception:      # noqa: BLE001 - config ilegível não liga persistência
        bloco = {}
    if isinstance(bloco, dict):
        for chave in DEFAULT_SETTINGS:
            if chave in bloco:
                atual[chave] = bloco[chave]
    return atual


def enabled() -> bool:
    return bool(settings().get('enabled'))


# ── criptografia ─────────────────────────────────────────────────────────────

def _key() -> bytes:
    """256 bits de chave.

    O cofre do SO é consultado **somente** sob opt-in
    (`AI_BRIDGE_RESULTS_USE_KEYRING=1`): em host sem keyring a leitura pode
    bloquear/promptar, e um armazenamento opcional não pode travar a gravação. O
    padrão é arquivo 0600 ao lado do banco, nunca dentro dele.
    """
    from . import config

    if os.environ.get('AI_BRIDGE_RESULTS_USE_KEYRING') == '1':
        try:
            material = config._get_key('results-key') or ''
        except Exception:      # noqa: BLE001 - keyring indisponível neste host
            material = ''
        if material:
            return hashlib.sha256(material.encode('utf-8')).digest()

    caminho = _key_path()
    try:
        existente = caminho.read_bytes()
    except FileNotFoundError:
        existente = b''
    except OSError as exc:
        # Chave existe mas não pôde ser lida (lock de antivírus, permissão): criar outra
        # aqui transformaria todo o histórico em lixo indecifrável.
        raise ResultsError(
            'no_key', f'chave de criptografia existe mas não pôde ser lida: {exc}')
    if len(existente) == 32:
        return existente
    if existente:
        raise ResultsError('no_key',
                           'chave de criptografia com tamanho inválido; não vou sobrescrever')
    novo = secrets.token_bytes(32)
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        # O_EXCL evita que dois saves concorrentes gerem chaves diferentes e um
        # sobrescreva a do outro.
        fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            handle.write(novo)
    except FileExistsError:
        # Outra thread/processo criou a chave primeiro: usa a dele, não a minha.
        return _key()
    except OSError as exc:
        raise ResultsError('no_key', f'não foi possível guardar a chave de criptografia: {exc}')
    from . import fs_security

    restricao = fs_security.restrict_to_owner(caminho)
    if not restricao.get('ok'):
        try:
            caminho.unlink()
        except OSError:
            pass
        raise ResultsError('no_key',
                           'chave descartada: não foi possível restringi-la ao dono ('
                           + str(restricao.get('error') or 'motivo desconhecido') + ')')
    return novo


def _aesgcm():
    """Importa AES-GCM ou explica a falta — nunca grava em claro por ausência."""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ModuleNotFoundError as exc:      # pragma: no cover - dependência declarada
        raise ResultsError(
            'no_crypto',
            'criptografia indisponível (instale cryptography>=42); '
            'o resultado NÃO foi gravado em claro') from exc
    return AESGCM


def _encrypt(texto: str) -> bytes:
    AESGCM = _aesgcm()

    if not settings().get('encrypt', True):
        return b'plain:' + texto.encode('utf-8')
    nonce = secrets.token_bytes(12)
    return b'gcm:' + nonce + AESGCM(_key()).encrypt(nonce, texto.encode('utf-8'), None)


def _decrypt(blob: bytes) -> str:
    if blob.startswith(b'plain:'):
        return blob[6:].decode('utf-8')
    if not blob.startswith(b'gcm:'):
        raise ResultsError('corrupt', 'conteúdo em formato desconhecido')
    AESGCM = _aesgcm()

    nonce, dados = blob[4:16], blob[16:]
    try:
        return AESGCM(_key()).decrypt(nonce, dados, None).decode('utf-8')
    except Exception as exc:      # noqa: BLE001 - chave trocada ou conteúdo alterado
        raise ResultsError('corrupt', f'não foi possível decifrar o resultado: {exc}')


# ── banco ────────────────────────────────────────────────────────────────────

def _connect() -> sqlite3.Connection:
    caminho = db_path()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(caminho), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA busy_timeout=10000')
    from . import fs_security

    fs_security.restrict_to_owner(caminho)
    db.execute("""CREATE TABLE IF NOT EXISTS results (
        id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL,
        agent TEXT NOT NULL,
        created_at REAL NOT NULL,
        expires_at REAL,
        bytes INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        redacted INTEGER NOT NULL,
        encrypted INTEGER NOT NULL,
        content BLOB NOT NULL
    )""")
    db.execute('CREATE TABLE IF NOT EXISTS results_meta (k TEXT PRIMARY KEY, v TEXT)')
    try:
        db.execute("INSERT INTO results_meta (k, v) VALUES ('schema_version', ?)",
                   (str(SCHEMA_VERSION),))
        db.commit()
    except sqlite3.IntegrityError:
        pass
    return db


def purge_expired() -> int:
    """Remove o que passou da retenção. Devolve quantos saíram."""
    agora = time.time()
    with _connect() as db:
        cursor = db.execute('DELETE FROM results WHERE expires_at IS NOT NULL AND expires_at <= ?',
                            (agora,))
        return cursor.rowcount or 0


def total_bytes() -> int:
    with _connect() as db:
        linha = db.execute('SELECT COALESCE(SUM(bytes), 0) AS total FROM results').fetchone()
        return int(linha['total'] if linha else 0)


def save(job_id: str, agent: str, content: str, consent: bool,
         ttl_days: int | None = None) -> dict:
    """Grava o resultado SOMENTE com consentimento explícito."""
    if not consent:
        raise ConsentRequired('consent_required',
                              'resultado não foi gravado: falta consentimento explícito')
    conf = settings()
    if not conf.get('enabled'):
        raise ConsentRequired('disabled',
                              'armazenamento de resultados está desligado '
                              '(ligue em Configurações ou ai-bridge results enable)')
    if not isinstance(content, str) or not content.strip():
        raise ResultsError('empty', 'resultado vazio não é gravado')

    from . import context_exchange

    limpo = context_exchange.redact(content)
    mudou = limpo != content
    dados = limpo.encode('utf-8')
    limite_item = int(conf['max_item_bytes'])
    if len(dados) > limite_item:
        raise ResultsError('item_too_large',
                           f'resultado de {len(dados)} bytes passa do limite por item '
                           f'({limite_item} bytes)')

    purge_expired()
    if total_bytes() + len(dados) > int(conf['max_bytes']):
        raise QuotaExceeded('quota',
                            'cota de armazenamento de resultados cheia; rode '
                            'ai-bridge results purge para liberar espaço')

    dias = int(ttl_days if ttl_days is not None else conf['retention_days'])
    agora = time.time()
    identificador = secrets.token_hex(8)
    registro = {
        'id': identificador,
        'job_id': str(job_id)[:120],
        'agent': str(agent)[:60],
        'created_at': agora,
        'expires_at': agora + dias * 86400 if dias > 0 else None,
        'bytes': len(dados),
        'sha256': hashlib.sha256(dados).hexdigest(),
        'redacted': mudou,      # nome histórico: significa 'o texto MUDOU na redação'
        'redaction_changed': mudou,   # nome honesto, para quem for ler daqui pra frente
        'redaction_note': ('redação é barreira por padrão conhecido, não garantia: '
                           "'redacted': False não prova ausência de segredo"),
        'encrypted': bool(conf.get('encrypt', True)),
    }
    blob = _encrypt(limpo)
    with _connect() as db:
        db.execute("""INSERT INTO results
            (id, job_id, agent, created_at, expires_at, bytes, sha256, redacted, encrypted, content)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                   (registro['id'], registro['job_id'], registro['agent'],
                    registro['created_at'], registro['expires_at'], registro['bytes'],
                    registro['sha256'], int(registro['redacted']),
                    int(registro['encrypted']), blob))
    return registro


def listing() -> list[dict]:
    purge_expired()
    with _connect() as db:
        linhas = db.execute("""SELECT id, job_id, agent, created_at, expires_at, bytes,
                                      sha256, redacted, encrypted
                               FROM results ORDER BY created_at DESC""").fetchall()
    return [dict(linha) for linha in linhas]


def _row(result_id: str) -> sqlite3.Row:
    with _connect() as db:
        linha = db.execute('SELECT * FROM results WHERE id = ?', (result_id,)).fetchone()
    if linha is None:
        raise NotFound('not_found', f'resultado não encontrado: {result_id}')
    # Retenção é limite duro: vale na gravação E na leitura. Linha vencida não é
    # legível por id (antes só o listing() a escondia).
    expira = linha['expires_at'] if 'expires_at' in linha.keys() else None
    if expira and float(expira) <= time.time():
        try:
            with _connect() as db:
                db.execute('DELETE FROM results WHERE id = ?', (result_id,))
                db.commit()
        except sqlite3.Error:
            pass
        raise NotFound('expired', f'resultado expirado pela retenção: {result_id}')
    return linha


def read(result_id: str) -> dict:
    """Conteúdo decifrado + verificação de integridade."""
    linha = _row(result_id)
    texto = _decrypt(bytes(linha['content']))
    digest = hashlib.sha256(texto.encode('utf-8')).hexdigest()
    if digest != linha['sha256']:
        raise ResultsError('corrupt', 'conteúdo não confere com o hash gravado')
    return {
        'schema': SCHEMA,
        'id': linha['id'],
        'job_id': linha['job_id'],
        'agent': linha['agent'],
        'created_at': linha['created_at'],
        'expires_at': linha['expires_at'],
        'bytes': linha['bytes'],
        'sha256': linha['sha256'],
        'redacted': bool(linha['redacted']),
        'encrypted': bool(linha['encrypted']),
        'content': texto,
    }


def delete(result_id: str) -> bool:
    with _connect() as db:
        cursor = db.execute('DELETE FROM results WHERE id = ?', (result_id,))
        return (cursor.rowcount or 0) > 0


def delete_batch(older_than_days: int | None = None, everything: bool = False) -> int:
    """Exclusão em lote: por idade ou tudo (exige `everything=True` explícito)."""
    if not everything and older_than_days is None:
        raise ResultsError('missing_scope',
                           'exclusão em lote exige --older-than DIAS ou --all')
    with _connect() as db:
        if everything:
            cursor = db.execute('DELETE FROM results')
        else:
            corte = time.time() - int(older_than_days or 0) * 86400
            cursor = db.execute('DELETE FROM results WHERE created_at <= ?', (corte,))
        return cursor.rowcount or 0


def export(result_id: str) -> dict:
    """Exportação segura: redação aplicada de novo antes de sair."""
    from . import context_exchange

    dados = read(result_id)
    dados['content'] = context_exchange.redact(dados['content'])
    dados['exported_at'] = time.time()
    return dados


def status() -> dict:
    conf = settings()
    itens = listing()
    return {
        'ok': True,
        'schema': SCHEMA,
        'enabled': bool(conf.get('enabled')),
        'settings': {chave: conf[chave] for chave in DEFAULT_SETTINGS},
        'db': str(db_path()),
        'counts': {'total': len(itens),
                   'bytes': total_bytes(),
                   'redacted': len([item for item in itens if item['redacted']])},
        'items': itens,
    }


def set_enabled(valor: bool) -> bool:
    """Liga/desliga a persistência no config.json (consentimento global)."""
    from . import config

    try:
        dados = config.load()
        settings = dados.setdefault('settings', {})
        bloco = settings.get('results')
        if not isinstance(bloco, dict):
            bloco = {}
        bloco['enabled'] = bool(valor)
        settings['results'] = bloco
        config.save(dados)
    except Exception as exc:      # noqa: BLE001 - devolve falha para a CLI
        raise ResultsError('config', f'não foi possível alterar o config.json: {exc}')
    return enabled() is bool(valor)
