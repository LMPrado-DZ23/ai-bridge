"""Local job metadata. Never persist prompts, credentials or agent output."""
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

TRANSITIONS = {
    "queued": {"running", "cancelled"},
    "running": {"succeeded", "failed", "timed_out"},
}

class JobStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, agent TEXT NOT NULL,
                state TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
                updated TEXT DEFAULT CURRENT_TIMESTAMP)""")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def create(self, agent):
        from ai_bridge.agents import COMMANDS
        if agent not in COMMANDS:
            raise ValueError("Unknown agent")
        job = uuid.uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO jobs(id,agent,state) VALUES(?,?,'queued')", (job, agent))
        return job

    def get(self, job):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
            if row is None:
                raise KeyError(job)
            return dict(row)

    def transition(self, job, expected, target):
        if target not in TRANSITIONS.get(expected, set()):
            raise ValueError("Invalid transition")
        with closing(self.connect()) as db, db:
            cursor = db.execute(
                "UPDATE jobs SET state=?,updated=CURRENT_TIMESTAMP WHERE id=? AND state=?",
                (target, job, expected))
            return cursor.rowcount == 1

    def run(self, agent, prompt, repository, *, consent=False, timeout=300):
        from ai_bridge.agents import delegate
        if consent is not True:
            raise PermissionError("Explicit consent required")
        job = self.create(agent)
        if not self.transition(job, "queued", "running"):
            raise RuntimeError("Job not claimed")
        try:
            result = delegate(agent, prompt, repository, consent=True, timeout=timeout)
        except BaseException:
            self.transition(job, "running", "failed")
            raise
        state = ("timed_out" if result.get("status") == "timeout"
                 else "succeeded" if result["returncode"] == 0 else "failed")
        self.transition(job, "running", state)
        return {"job_id": job, **result}
