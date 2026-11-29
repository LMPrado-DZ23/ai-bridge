"""Runner real de processo para o supervisor (F3).

Liga um `RunPlan` (F2) a um `Popen` sem shell, com:

* prompt por **stdin** quando a CLI declara isso (evita `argv` visível);
* leitura **incremental** com limite de bytes — o excedente é descartado mas
  continua sendo drenado para o filho não travar em pipe cheio;
* timeout e cancelamento que encerram a **árvore** de processos e só declaram
  cancelado quando o término é confirmado (`terminated`).

Nada aqui escolhe política: o chamador decide o que fazer com o resultado.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time

from ..supervisor import RunnerResult
from .execution import RunRequest, RunPlan
from .procs import terminate_tree

CHUNK_BYTES = 8192
POLL_SECONDS = 0.05


def run_plan(request: RunRequest, plan: RunPlan, *, cancel_event=None,
             env: dict | None = None, terminate=terminate_tree) -> RunnerResult:
    """Executa o plano e devolve um resultado normalizado."""
    creation_flags = 0
    popen_kwargs: dict = {}
    if sys.platform == 'win32':
        creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    else:
        popen_kwargs['start_new_session'] = True

    process = subprocess.Popen(
        list(plan.argv),
        cwd=plan.cwd,
        stdin=subprocess.PIPE if plan.stdin_prompt else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        shell=False,
        env=env,
        creationflags=creation_flags,
        **popen_kwargs,
    )

    limit = int(request.limits.max_output_bytes)
    collected = bytearray()
    state = {'truncated': False, 'bytes': 0}

    def reader():
        stream = process.stdout
        if stream is None:
            return
        while True:
            try:
                chunk = stream.read(CHUNK_BYTES)
            except (OSError, ValueError):
                return
            if not chunk:
                return
            state['bytes'] += len(chunk)
            room = limit - len(collected)
            if room > 0:
                collected.extend(chunk[:room])
            if len(chunk) > room:
                state['truncated'] = True

    drain = threading.Thread(target=reader, daemon=True, name='ai-bridge-runner-reader')
    drain.start()

    if plan.stdin_prompt and process.stdin is not None:
        try:
            process.stdin.write(request.prompt.encode('utf-8', 'replace'))
            process.stdin.write(b'\n')
            process.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass

    deadline = time.time() + float(request.limits.timeout_seconds)
    timed_out = False
    cancelled = False
    while process.poll() is None:
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            break
        if time.time() > deadline:
            timed_out = True
            break
        time.sleep(POLL_SECONDS)

    termination = 'n/a'
    if timed_out or cancelled:
        termination = terminate(process)

    try:
        returncode = process.wait(timeout=10)
    except subprocess.TimeoutExpired:      # pragma: no cover - defensivo
        returncode = None
        termination = 'unknown'

    drain.join(timeout=5)
    try:
        if process.stdin is not None and not process.stdin.closed:
            process.stdin.close()
    except (OSError, ValueError):
        pass

    output = collected.decode('utf-8', 'replace')
    return RunnerResult(
        returncode=None if (timed_out or cancelled) else returncode,
        timed_out=timed_out,
        terminated=termination if (timed_out or cancelled) else 'n/a',
        output_bytes=state['bytes'],
        truncated=state['truncated'],
        output=output,
    )


def make_runner(resolve):
    """Adapta `run_plan` ao contrato do Supervisor (`runner(payload, event)`).

    ``resolve(payload)`` devolve ``(request, plan)``. Mantém o supervisor
    independente de como o payload é montado.
    """
    def runner(payload, cancel_event):
        request, plan = resolve(payload)
        return run_plan(request, plan, cancel_event=cancel_event)
    return runner
