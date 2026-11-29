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

def test_consent(tmp_path):
    store = JobStore(tmp_path / "jobs.db")
    with pytest.raises(PermissionError):
        store.run("codex", "review", ".")
