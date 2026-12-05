import pytest
from ai_bridge.agent_jobs import JobStore

def test_persistence(tmp_path):
    path = tmp_path / "jobs.db"
    store = JobStore(path)
    job = store.create("codex")
    assert store.transition(job, "queued", "running")
    assert not store.transition(job, "queued", "running")
    assert JobStore(path).get(job)["state"] == "running"
    assert store.transition(job, "running", "succeeded")

def test_invalid_transition(tmp_path):
    store = JobStore(tmp_path / "jobs.db")
    job = store.create("claude")
    with pytest.raises(ValueError):
        store.transition(job, "queued", "succeeded")

def test_runner_is_not_called_without_a_payload(tmp_path):
    """Sem payload em memória o supervisor não inventa execução."""
    from ai_bridge.supervisor import Supervisor

    store = JobStore(tmp_path / "jobs.db")
    called = []
    sup = Supervisor(store, lambda payload, event: called.append(payload))
    job = sup.submit("codex", None)
    sup.run_once()
    assert store.get(job)["state"] == "failed"
    assert called == []


def test_same_idempotency_key_returns_the_same_job_even_under_race(tmp_path, monkeypatch):
    """Duas criações com a mesma chave devolvem o MESMO job, sem estourar IntegrityError."""
    import sqlite3

    from ai_bridge import agent_jobs

    store = agent_jobs.JobStore(str(tmp_path / 'jobs.db'))
    primeiro = store.create('codex', idempotency_key='chave-1')
    assert store.create('codex', idempotency_key='chave-1') == primeiro

    # Corrida: o SELECT inicial não acha nada (outra thread gravou no meio) e o INSERT
    # viola o índice único. Tem de devolver o job existente, não levantar.
    criado = store.create('claude', idempotency_key='chave-2')
    original = store.connect

    class ConexaoQueFalhaNoInsert:
        def __init__(self, real):
            self._real = real

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self._real.close()

        def execute(self, sql, *params):
            if sql.strip().startswith('INSERT INTO jobs'):
                raise sqlite3.IntegrityError('UNIQUE constraint failed')
            return self._real.execute(sql, *params)

        def close(self):
            self._real.close()

        def commit(self):
            self._real.commit()

    monkeypatch.setattr(store, 'connect',
                        lambda: ConexaoQueFalhaNoInsert(original()))
    assert store.create('claude', idempotency_key='chave-2') == criado


def test_claim_lock_serializes_same_process_workers_without_changing_state(tmp_path):
    """Workers locais não devem disputar BEGIN IMMEDIATE em paralelo."""
    from concurrent.futures import ThreadPoolExecutor

    store = JobStore(tmp_path / 'jobs.db')
    jobs = [store.create('codex', idempotency_key=f'claim-{i}') for i in range(12)]

    def claim_all():
        claimed = []
        while True:
            job = store.claim_next(lease_seconds=30)
            if job is None:
                return claimed
            claimed.append(job)

    with ThreadPoolExecutor(max_workers=4) as pool:
        claimed = [job for future in [pool.submit(claim_all) for _ in range(4)]
                   for job in future.result()]

    assert set(claimed) == set(jobs)
    assert len(claimed) == len(jobs)
