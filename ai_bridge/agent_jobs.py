"""Local job metadata. Never persist prompts, credentials or agent output.

Hardened in F1 (see docs/engineering/SECURITY_AUDIT.md):

* the state machine can express cancellation and crash recovery
  (``cancel_requested``, ``cancelled``, ``interrupted``);
* ``interrupt_stale`` recovers rows stranded in ``running`` by a crash;
* ``list`` lets the desktop/CLI enumerate jobs;
* SQLite runs with WAL, a busy timeout and a versioned schema.
"""
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

SCHEMA_VERSION = 2
DB_ENV = 'AI_BRIDGE_JOBS_DB'


def default_db_path() -> Path:
    """Caminho do banco de jobs, sobrescrevível por ambiente (testes/CLI)."""
    override = os.environ.get(DB_ENV)
    if override:
        return Path(override)
    return Path.home() / '.ai-bridge' / 'jobs.db'

TRANSITIONS = {
    "queued": {"running", "cancelled"},
    "running": {"succeeded", "failed", "timed_out", "cancel_requested"},
    "cancel_requested": {"cancelled", "failed"},
}

# States that can never come back: a restart must not resurrect them.
TERMINAL_STATES = frozenset({"succeeded", "failed", "timed_out", "cancelled", "interrupted"})

# Workers do mesmo Supervisor são threads e compartilham o mesmo SQLite. A
# transação ``BEGIN IMMEDIATE`` já garante exclusão entre processos, mas deixar
# várias threads disputarem o lock nativo acrescenta espera p95 imprevisível.
# Serializar só a tomada de lease reduz essa espera sem alterar a garantia
# cross-process do SQLite.
_CLAIM_LOCK = threading.Lock()


class JobStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, agent TEXT NOT NULL,
                state TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
                updated TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_epoch REAL NOT NULL DEFAULT 0,
                idempotency_key TEXT,
                goal_id TEXT DEFAULT '',
                goal_checkpoint_seq INTEGER NOT NULL DEFAULT 0,
                lease_until REAL NOT NULL DEFAULT 0,
                failure_kind TEXT DEFAULT '',
                failure_hint TEXT DEFAULT '')""")
            db.execute("CREATE INDEX IF NOT EXISTS jobs_state_idx ON jobs(state)")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS jobs_idem_idx "
                       "ON jobs(idempotency_key) WHERE idempotency_key IS NOT NULL")
            db.execute("CREATE INDEX IF NOT EXISTS jobs_updated_idx ON jobs(updated_epoch)")
            self._migrate(db)

    def _migrate(self, db):
        db.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        row = db.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            db.execute("INSERT INTO schema_version(version) VALUES (?)", (SCHEMA_VERSION,))
            return
        # Forward-only migrations; each step must be idempotent.
        columns = {r[1] for r in db.execute("PRAGMA table_info(jobs)").fetchall()}
        if "updated_epoch" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN updated_epoch REAL NOT NULL DEFAULT 0")
        if "idempotency_key" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN idempotency_key TEXT")
        if "lease_until" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN lease_until REAL NOT NULL DEFAULT 0")
        if "failure_kind" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN failure_kind TEXT DEFAULT ''")
        if "failure_hint" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN failure_hint TEXT DEFAULT ''")
        if "goal_id" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN goal_id TEXT DEFAULT ''")
        if "goal_checkpoint_seq" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN goal_checkpoint_seq INTEGER NOT NULL DEFAULT 0")
        db.execute("UPDATE schema_version SET version=?", (SCHEMA_VERSION,))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=10000")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def create(self, agent, idempotency_key=None, *, goal_id='', goal_checkpoint_seq=0):
        """Cria um job `queued`. Com a mesma chave, devolve o job existente.

        Valida contra o registro de agentes (SPECS), não contra o runner
        experimental antigo — o runtime novo não depende de `agents.py`.
        """
        from ai_bridge.agent_registry import SPECS
        if agent not in {spec.id for spec in SPECS}:
            raise ValueError("Unknown agent")
        if idempotency_key is not None:
            with closing(self.connect()) as db:
                row = db.execute("SELECT id FROM jobs WHERE idempotency_key=?",
                                 (str(idempotency_key),)).fetchone()
                if row is not None:
                    return str(row[0])
        job = uuid.uuid4().hex
        try:
            with closing(self.connect()) as db, db:
                db.execute(
                    "INSERT INTO jobs(id,agent,state,updated_epoch,idempotency_key,"
                       "goal_id,goal_checkpoint_seq) VALUES(?,?,'queued',?,?,?,?)",
                    (job, agent, time.time(),
                     str(idempotency_key) if idempotency_key is not None else None,
                     str(goal_id or '')[:80], max(0, int(goal_checkpoint_seq or 0))))
            return job
        except sqlite3.IntegrityError:
            # Corrida: duas submissões com a mesma chave passaram pelo SELECT vazio e a
            # segunda viola o índice único. A promessa é "mesma chave, mesmo job" — então
            # devolvemos o job que a outra gravou em vez de estourar.
            if idempotency_key is None:
                raise
            with closing(self.connect()) as db:
                row = db.execute("SELECT id FROM jobs WHERE idempotency_key=?",
                                 (str(idempotency_key),)).fetchone()
            if row is None:
                raise
            return str(row[0])

    def get(self, job):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
            if row is None:
                raise KeyError(job)
            return dict(row)

    def list(self, state=None, limit=50):
        limit = max(1, min(int(limit), 500))
        query = "SELECT * FROM jobs"
        params = []
        if state:
            query += " WHERE state=?"
            params.append(str(state))
        query += " ORDER BY updated_epoch DESC, created DESC LIMIT ?"
        params.append(limit)
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(query, params).fetchall()]

    def transition(self, job, expected, target):
        if target not in TRANSITIONS.get(expected, set()):
            raise ValueError("Invalid transition")
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                "UPDATE jobs SET state=?,updated=CURRENT_TIMESTAMP,updated_epoch=? "
                "WHERE id=? AND state=?",
                (target, time.time(), job, expected))
            return cursor.rowcount == 1

    def cancel(self, job):
        """Request cancellation. Confirmation is a separate, later transition."""
        if self.transition(job, "queued", "cancelled"):
            return "cancelled"
        if self.transition(job, "running", "cancel_requested"):
            return "cancel_requested"
        raise ValueError("Job cannot be cancelled in its current state")

    def confirm_cancelled(self, job):
        """Called only after the process tree is confirmed dead."""
        if not self.transition(job, "cancel_requested", "cancelled"):
            raise ValueError("Job is not awaiting cancellation confirmation")
        return True

    def claim_next(self, lease_seconds=60.0):
        """Move o job `queued` mais antigo para `running` e toma um lease.

        A seleção e o UPDATE acontecem na mesma transação `BEGIN IMMEDIATE`,
        então dois workers nunca pegam o mesmo job.
        """
        now = time.time()
        with _CLAIM_LOCK:
            with closing(self.connect()) as db:
                try:
                    db.execute("BEGIN IMMEDIATE")
                    row = db.execute(
                        "SELECT id FROM jobs WHERE state='queued' ORDER BY created LIMIT 1"
                    ).fetchone()
                    if row is None:
                        db.rollback()
                        return None
                    cursor = db.execute(
                        "UPDATE jobs SET state='running', updated=CURRENT_TIMESTAMP,"
                        " updated_epoch=?, lease_until=? WHERE id=? AND state='queued'",
                        (now, now + float(lease_seconds), row[0]))
                    db.commit()
                    return str(row[0]) if cursor.rowcount == 1 else None
                except Exception:
                    db.rollback()
                    raise

    def count(self):
        """Total de jobs no banco (sem o teto de `list`)."""
        with closing(self.connect()) as db:
            return int(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])

    def count_active(self):
        """Jobs que ainda ocupam a fila (nem terminais nem presos)."""
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT COUNT(*) FROM jobs WHERE state IN "
                "('queued','running','cancel_requested')").fetchone()
            return int(row[0])

    def prune(self, older_than_days=30, *, dry_run=False):
        """Remove jobs **terminais** mais velhos que N dias.

        Nunca toca em `queued`/`running`/`cancel_requested`: apagar um job em
        execução perderia o rastro de um processo vivo. Com `dry_run` apenas
        conta. Retorna quantos jobs seriam/e foram removidos.
        """
        cutoff = time.time() - max(0.0, float(older_than_days)) * 86400
        marks = ','.join('?' * len(TERMINAL_STATES))
        states = tuple(TERMINAL_STATES)
        with closing(self.connect()) as db, db:
            total = db.execute(
                f"SELECT COUNT(*) FROM jobs WHERE state IN ({marks}) AND updated_epoch < ?",
                (*states, cutoff)).fetchone()[0]
            if dry_run:
                return int(total)
            db.execute(
                f"DELETE FROM jobs WHERE state IN ({marks}) AND updated_epoch < ?",
                (*states, cutoff))
            return int(total)

    def set_failure(self, job, kind: str, hint: str = '') -> bool:
        """Registra só o rótulo da falha — nunca a saída do agente."""
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                "UPDATE jobs SET failure_kind=?, failure_hint=?, updated_epoch=? WHERE id=?",
                (str(kind)[:40], str(hint)[:200], time.time(), job))
            return cursor.rowcount == 1

    def heartbeat(self, job, lease_seconds=60.0):
        """Renova o lease enquanto o worker está vivo."""
        now = time.time()
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                "UPDATE jobs SET updated_epoch=?, lease_until=? "
                "WHERE id=? AND state IN ('running','cancel_requested')",
                (now, now + float(lease_seconds), job))
            return cursor.rowcount == 1

    def reclaim_expired(self, now=None):
        """Jobs com lease vencido pertencem a worker morto: viram `interrupted`."""
        moment = float(now if now is not None else time.time())
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                "UPDATE jobs SET state='interrupted', updated=CURRENT_TIMESTAMP,"
                " updated_epoch=? WHERE state IN ('running','cancel_requested')"
                " AND lease_until > 0 AND lease_until < ?", (moment, moment))
            return cursor.rowcount

    def interrupt_stale(self, max_age_seconds=900):
        """Mark jobs stranded by a crash as interrupted. Returns how many."""
        cutoff = time.time() - max(1, float(max_age_seconds))
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                "UPDATE jobs SET state='interrupted',updated=CURRENT_TIMESTAMP,updated_epoch=? "
                "WHERE state IN ('running','cancel_requested') AND updated_epoch < ?",
                (time.time(), cutoff))
            return cursor.rowcount

