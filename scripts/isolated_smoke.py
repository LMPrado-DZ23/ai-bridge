"""Prepara estado descartável para os smoke tests locais.

Os scripts de homologação não devem tocar o perfil do operador quando alguém os
executa diretamente. Variáveis já fornecidas continuam tendo precedência; os
demais stores passam a compartilhar um diretório temporário do próprio smoke.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def prepare() -> Path:
    root = Path(os.environ.get('AI_BRIDGE_SMOKE_ROOT', '') or
                tempfile.mkdtemp(prefix='ai-bridge-smoke-')).resolve()
    root.mkdir(parents=True, exist_ok=True)
    defaults = {
        'AI_BRIDGE_CONFIG': root / 'config.json',
        'AI_BRIDGE_TOKENS_FILE': root / 'proxy-tokens.json',
        'AI_BRIDGE_JOBS_DB': root / 'jobs.db',
        'AI_BRIDGE_RESULTS_DB': root / 'results.db',
        'AI_BRIDGE_RESULTS_KEY': root / 'results.key',
        'AI_BRIDGE_VERSION_CACHE': root / 'versions.json',
        'AI_BRIDGE_EVENTLOG_DIR': root / 'logs',
        'AI_BRIDGE_HANDOFF_DIR': root / 'handoffs',
        'AI_BRIDGE_POLICY_FILE': root / 'execution-policy.json',
    }
    for name, value in defaults.items():
        os.environ.setdefault(name, str(value))
    return root
