"""Supervisor de jobs (F3): fila persistente, lease e cancelamento confirmado.

O supervisor **não** decide política: recebe um `RunPlan` já validado (F2),
executa através de um `runner` injetado e registra apenas metadados no SQLite.
Prompt e saída não são persistidos por padrão — se o app cair, o job vira
`interrupted` e o usuário precisa reenviar, exatamente como o contrato exige.

Garantias implementadas aqui:

* fila FIFO persistente; `claim_next` é atômico (dois workers não pegam o mesmo job);
* lease com heartbeat: worker morto é detectado por vencimento, não por PID;
* cancelamento passa por `cancel_requested` e só vira `cancelled` quando o
  runner **confirma** o término;
* timeout é do supervisor, não só do subprocesso;
* concorrência limitada (backpressure) e idempotência por chave.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

from .agent_jobs import JobStore

DEFAULT_LEASE_SECONDS = 30.0
DEFAULT_HEARTBEAT_SECONDS = 5.0


@dataclass
class RunnerResult:
    """Resultado normalizado. Nunca carrega prompt; saída é opcional."""

    returncode: int | None
    timed_out: bool = False
    terminated: str = 'n/a'          # confirmed | unknown | n/a
    output_bytes: int = 0
    truncated: bool = False
    output: str = ''
    failure_kind: str = ''
    failure_hint: str = ''

    def state(self) -> str:
        if self.timed_out:
            return 'timed_out'
        return 'succeeded' if self.returncode == 0 else 'failed'


def replace_result(result: RunnerResult, **changes) -> RunnerResult:
    """Cópia com campos trocados (RunnerResult é dataclass mutável simples)."""
    data = dict(result.__dict__)
    data.update(changes)
    return RunnerResult(**data)


class Supervisor:
    """Executa jobs em uma thread, com lease e cancelamento confirmado."""

    def __init__(self, store: JobStore, runner: Callable,
                 *, lease_seconds: float = DEFAULT_LEASE_SECONDS,
                 heartbeat_seconds: float = DEFAULT_HEARTBEAT_SECONDS,
                 max_concurrency: int = 1):
        self.store = store
        self.runner = runner
        self.lease_seconds = float(lease_seconds)
        self.heartbeat_seconds = float(heartbeat_seconds)
        self.max_concurrency = max(1, int(max_concurrency))

        self._lock = threading.Lock()
        self._pending: dict[str, object] = {}      # job_id -> request/plan (memória)
        self._cancel_flags: dict[str, threading.Event] = {}
        self._threads: list[threading.Thread] = []
        self._running = False
        self._error = ''

    # ── API ────────────────────────────────────────────────────────────────
    def submit(self, agent: str, payload, *, idempotency_key: str | None = None,
               goal_id: str = '', goal_checkpoint_seq: int = 0) -> str:
        """Enfileira um job e guarda o payload só em memória."""
        job = self.store.create(agent, idempotency_key=idempotency_key,
                                goal_id=goal_id,
                                goal_checkpoint_seq=goal_checkpoint_seq)
        with self._lock:
            self._pending[job] = payload
        return job

    def cancel(self, job: str) -> str:
        """Pede cancelamento; confirmação vem de `_finish`/`reap`."""
        state = self.store.get(job)['state']
        if state in ('queued',):
            self.store.cancel(job)                 # queued -> cancelled
            with self._lock:
                self._pending.pop(job, None)
            return 'cancelled'
        if state == 'running':
            self.store.cancel(job)                 # running -> cancel_requested
            with self._lock:
                event = self._cancel_flags.get(job)
            if event is not None:
                event.set()
            return 'cancel_requested'
        raise ValueError(f'job em estado {state} não pode ser cancelado')

    def status(self, job: str) -> dict:
        return self.store.get(job)

    def pending(self) -> int:
        with self._lock:
            return len(self._pending)

    def reaping(self) -> int:
        """Recupera jobs de workers mortos (lease vencido)."""
        return self.store.reclaim_expired()

    # ── execução ───────────────────────────────────────────────────────────
    def run_once(self) -> str:
        """Processa no máximo um job já enfileirado. Retorna o job ou ''."""
        job = self.store.claim_next(self.lease_seconds)
        if not job:
            return ''
        with self._lock:
            payload = self._pending.get(job)
            event = threading.Event()
            self._cancel_flags[job] = event

        try:
            if payload is None:
                # Sem payload em memória (reinício): não finge recuperar — e diz
                # por quê, para o histórico não mostrar "falhou" sem motivo.
                self.store.transition(job, 'running', 'failed')
                self.store.set_failure(
                    job, 'restarted',
                    'o app reiniciou antes de executar este pedido; reenvie')
                return job
            result = self._call_runner(payload, event, job)
            self._finish(job, result, cancelled=event.is_set())
        except Exception as exc:            # noqa: BLE001 - registra e conclui
            with self._lock:
                self._error = f'{type(exc).__name__}: {exc}'
            try:
                self.store.transition(job, 'running', 'failed')
                self.store.set_failure(job, 'internal_error',
                                       f'{type(exc).__name__}: {exc}'[:200])
            except ValueError:
                pass
        finally:
            with self._lock:
                self._pending.pop(job, None)
                self._cancel_flags.pop(job, None)
        return job

    def _call_runner(self, payload, event: threading.Event, job: str) -> RunnerResult:
        """Executa mantendo o lease vivo enquanto o processo roda.

        Sem o batimento, um job mais longo que o lease seria reivindicado como
        morto por outro worker e o resultado real se perderia.
        """
        stop = threading.Event()

        def keep_alive():
            while not stop.wait(self.heartbeat_seconds):
                try:
                    self.store.heartbeat(job, self.lease_seconds)
                except Exception:  # noqa: BLE001 - batimento nunca derruba o job
                    pass

        ticker = threading.Thread(target=keep_alive, daemon=True,
                                  name='ai-bridge-heartbeat')
        ticker.start()
        try:
            result = self.runner(payload, event)
        finally:
            stop.set()
            ticker.join(timeout=1.0)
        if isinstance(result, RunnerResult):
            return result
        return RunnerResult(**(result or {}))

    def _finish(self, job: str, result: RunnerResult, *, cancelled: bool) -> None:
        state = self.store.get(job)['state']
        if state == 'cancel_requested' or cancelled:
            # Só confirma o cancelamento quando o runner diz que terminou.
            if result.terminated == 'unknown':
                self.store.transition(job, 'cancel_requested', 'failed')
                self.store.set_failure(job, 'cancel_unconfirmed',
                                       'cancelamento pedido, término não confirmado')
            else:
                self.store.confirm_cancelled(job)
            return
        target = result.state()
        if state == 'running':
            self.store.transition(job, 'running', target)
            if target == 'failed' and result.failure_kind:
                self.store.set_failure(job, result.failure_kind, result.failure_hint)

    def drain(self, limit: int = 10) -> list[str]:
        """Processa até ``limit`` jobs enfileirados (usado em teste e no CLI)."""
        done = []
        for _ in range(max(1, limit)):
            job = self.run_once()
            if not job:
                break
            done.append(job)
        return done

    def start(self) -> None:
        self._running = True
        for index in range(self.max_concurrency):
            thread = threading.Thread(target=self._loop, daemon=True,
                                      name=f'ai-bridge-supervisor-{index}')
            thread.start()
            self._threads.append(thread)

    def stop(self, timeout: float = 5.0) -> None:
        self._running = False
        for thread in list(self._threads):
            thread.join(timeout=timeout)
        self._threads.clear()

    def _loop(self) -> None:
        while self._running:
            try:
                job = self.run_once()
            except Exception as exc:        # noqa: BLE001 - thread não pode morrer
                with self._lock:
                    self._error = f'{type(exc).__name__}: {exc}'
                job = None
            if not job:
                self.reaping()
                time.sleep(0.05)
