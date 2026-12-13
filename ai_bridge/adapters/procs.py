"""Primitivas de processo compartilhadas (F3).

Extraído de `agents.py` para ser usado tanto pelo runner experimental quanto
pelo runner de produção. Continua sem shell e sempre espera a saída real antes
de afirmar que o processo morreu.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

TERMINATION_GRACE_SECONDS = 5.0


def terminate_tree(process, *, platform: str | None = None) -> str:
    """Kill the child and its descendants. Returns 'confirmed' or 'unknown'.

    POSIX: the child is started in its own session, so the process group is
    signalled. Windows: ``taskkill /T`` (no Job Object yet). Either way the exit
    is awaited before claiming success.
    """
    platform = platform or sys.platform
    if process.poll() is not None:
        return "confirmed"

    if platform == "win32":
        kill_windows_tree(process)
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


def kill_windows_tree(process) -> None:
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
