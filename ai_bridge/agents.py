"""Experimental agent runner. Worktrees isolate edits, not OS permissions."""
import shutil
import subprocess
import tempfile
from pathlib import Path

COMMANDS = {
    "codex": ("codex", "exec", "--sandbox", "workspace-write", "--"),
    "claude": ("claude", "-p", "--"),
    "cursor": ("cursor-agent", "-p", "--"),
    "copilot": ("copilot", "-p"),
    "gemini": ("gemini", "-p"),
    "opencode": ("opencode", "run", "--"),
}

def discover():
    return {name: bool(shutil.which(args[0])) for name, args in COMMANDS.items()}

def delegate(agent, prompt, repository, *, consent=False, timeout=300):
    if consent is not True:
        raise PermissionError("Explicit consent to execute and share repository context required")
    if agent not in COMMANDS or not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Invalid agent or prompt")
    if prompt.startswith("-"):
        raise ValueError("Prompt must not start with a flag")
    if not 1 <= timeout <= 1800:
        raise ValueError("Invalid timeout")
    args = COMMANDS[agent]
    executable = shutil.which(args[0])
    if not executable:
        raise FileNotFoundError(args[0])
    if Path(executable).suffix.lower() in (".cmd", ".bat"):
        raise RuntimeError("Native executable required; shell wrappers are not supported")
    root = Path(repository).resolve(strict=True)
    git = shutil.which("git")
    if not git:
        raise FileNotFoundError("git")
    parent = Path(tempfile.mkdtemp(prefix="ai-bridge-"))
    worktree = parent / "workspace"
    subprocess.run([git, "-C", str(root), "worktree", "add", "--detach", str(worktree), "HEAD"],
                   check=True, capture_output=True, timeout=60)
    try:
        result = subprocess.run([executable, *args[1:], prompt], cwd=worktree,
                                stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, errors="replace", timeout=timeout, shell=False)
        return {"agent": agent, "returncode": result.returncode,
                "output": result.stdout, "worktree": str(worktree)}
    except subprocess.TimeoutExpired:
        return {"agent": agent, "returncode": None, "status": "timeout",
                "worktree": str(worktree)}
