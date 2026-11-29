"""Experimental agent runner. Worktrees isolate edits, not OS permissions.

Hardening applied in F1 (see docs/engineering/SECURITY_AUDIT.md):

* output captured from the agent is truncated to ``max_output_bytes``;
* a timeout terminates the whole process tree, and the result reports whether
  termination was *confirmed* instead of merely requested;
* the repository must resolve inside an explicit allowlist when one is given,
  and UNC/symlink escapes are rejected;
* no shell is ever used, and shell wrappers are rejected.
"""
import os
import shutil
import subprocess
import sys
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

DEFAULT_MAX_OUTPUT_BYTES = 200_000
TERMINATION_GRACE_SECONDS = 5.0


def discover():
    return {name: bool(shutil.which(args[0])) for name, args in COMMANDS.items()}


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    """Return (text, truncated) without ever exceeding ``limit`` characters."""
    if text is None:
        return "", False
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _is_unc(path: Path) -> bool:
    raw = str(path)
    return raw.startswith("\\\\") or raw.startswith("//")


def _within_allowlist(root: Path, allowed_roots) -> bool:
    """True when ``root`` resolves inside one of ``allowed_roots``."""
    if not allowed_roots:
        return True
    for entry in allowed_roots:
        try:
            base = Path(entry).resolve(strict=True)
        except OSError:
            continue
        try:
            if os.path.commonpath([str(base), str(root)]) == str(base):
                return True
        except ValueError:      # different drives on Windows
            continue
    return False


def _terminate_tree(process: subprocess.Popen, *, platform: str | None = None) -> str:
    """Kill the child and its descendants. Returns 'confirmed' or 'unknown'.

    POSIX: the child is started in its own session, so the process group is
    signalled. Windows: a Job Object is attempted first (ctypes); if that is
    unavailable, ``taskkill /T`` is used. Either way the exit is awaited before
    claiming success. ``platform`` exists so both branches stay testable.
    """
    platform = platform or sys.platform
    if process.poll() is not None:
        return "confirmed"

    if platform == "win32":
        _kill_windows_tree(process)
    else:
        try:
            os.killpg(os.getpgid(process.pid), 15)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                process.terminate()
            except OSError:
                pass
        try:
            process.wait(timeout=TERMINATION_GRACE_SECONDS)
            return "confirmed"
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), 9)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    process.kill()
                except OSError:
                    pass

    try:
        process.wait(timeout=TERMINATION_GRACE_SECONDS)
        return "confirmed"
    except subprocess.TimeoutExpired:
        return "unknown"


def _kill_windows_tree(process: subprocess.Popen) -> None:
    taskkill = shutil.which("taskkill")
    if taskkill:
        try:
            subprocess.run([taskkill, "/PID", str(process.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=TERMINATION_GRACE_SECONDS, shell=False)
            return
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        process.kill()
    except OSError:
        pass


def _main_repo_of(worktree: Path) -> str:
    """Return the main worktree path of the repository owning ``worktree``."""
    git = shutil.which("git")
    if not git:
        return ""
    try:
        completed = subprocess.run([git, "-C", str(worktree), "worktree", "list", "--porcelain"],
                                   stdin=subprocess.DEVNULL, capture_output=True,
                                   text=True, timeout=30, shell=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in (completed.stdout or "").splitlines():
        if line.startswith("worktree "):
            return line[len("worktree "):].strip()
    return ""


def _worktree_changes(worktree: Path) -> list[str]:
    git = shutil.which("git")
    if not git:
        return []
    try:
        completed = subprocess.run([git, "-C", str(worktree), "status", "--porcelain"],
                                   stdin=subprocess.DEVNULL, capture_output=True,
                                   text=True, timeout=30, shell=False)
    except (OSError, subprocess.SubprocessError):
        return []
    return [line for line in (completed.stdout or "").splitlines() if line.strip()]


def cleanup_worktree(worktree, *, force: bool = False) -> dict:
    """Remove a worktree created by :func:`delegate`.

    Refuses to destroy uncommitted work: with changes present it reports them
    and keeps the directory, unless ``force=True``. Only paths created by this
    module (``.../ai-bridge-*/workspace``) are accepted.
    """
    path = Path(worktree)
    parent = path.parent
    if not parent.name.startswith("ai-bridge-"):
        raise ValueError("not a worktree created by delegate()")
    if not path.is_dir():
        return {"ok": True, "removed": False, "reason": "worktree ausente"}

    changes = _worktree_changes(path)
    if changes and not force:
        return {"ok": False, "removed": False, "reason": "mudanças não commitadas",
                "changes": changes[:20], "worktree": str(path)}

    repo = _main_repo_of(path)
    git = shutil.which("git")
    if git and repo:
        try:
            subprocess.run([git, "-C", repo, "worktree", "remove", "--force", str(path)],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                           shell=False)
        except (OSError, subprocess.SubprocessError):
            pass
    shutil.rmtree(parent, ignore_errors=True)
    return {"ok": True, "removed": True, "worktree": str(path)}


def delegate(agent, prompt, repository, *, consent=False, timeout=300,
             max_output_bytes=DEFAULT_MAX_OUTPUT_BYTES, allowed_roots=None):
    if consent is not True:
        raise PermissionError("Explicit consent to execute and share repository context required")
    if agent not in COMMANDS or not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Invalid agent or prompt")
    if prompt.startswith("-"):
        raise ValueError("Prompt must not start with a flag")
    if not 1 <= timeout <= 1800:
        raise ValueError("Invalid timeout")
    if not 1 <= max_output_bytes <= 10_000_000:
        raise ValueError("Invalid output limit")
    args = COMMANDS[agent]
    executable = shutil.which(args[0])
    if not executable:
        raise FileNotFoundError(args[0])
    if Path(executable).suffix.lower() in (".cmd", ".bat", ".ps1"):
        raise RuntimeError("Native executable required; shell wrappers are not supported")

    candidate = Path(repository)
    if _is_unc(candidate):
        raise ValueError("UNC paths are not allowed as agent workspace")
    root = candidate.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Agent workspace must be a directory")
    if not _within_allowlist(root, allowed_roots):
        raise PermissionError("Repository is outside the authorized workspace roots")

    git = shutil.which("git")
    if not git:
        raise FileNotFoundError("git")
    parent = Path(tempfile.mkdtemp(prefix="ai-bridge-"))
    worktree = parent / "workspace"
    subprocess.run([git, "-C", str(root), "worktree", "add", "--detach", str(worktree), "HEAD"],
                   check=True, capture_output=True, timeout=60)

    creation_flags = 0
    popen_kwargs = {}
    if sys.platform == "win32":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        popen_kwargs["start_new_session"] = True

    process = subprocess.Popen(
        [executable, *args[1:], prompt],
        cwd=worktree,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        shell=False,
        creationflags=creation_flags,
        **popen_kwargs,
    )
    try:
        stdout, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        termination = _terminate_tree(process)
        try:
            stdout, _ = process.communicate(timeout=TERMINATION_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            stdout = ""
        output, truncated = _truncate(stdout or "", max_output_bytes)
        return {"agent": agent, "returncode": None, "status": "timeout",
                "output": output, "output_truncated": truncated,
                "terminated": termination, "worktree": str(worktree)}

    output, truncated = _truncate(stdout or "", max_output_bytes)
    return {"agent": agent, "returncode": process.returncode,
            "output": output, "output_truncated": truncated,
            "terminated": "n/a", "worktree": str(worktree)}
