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
