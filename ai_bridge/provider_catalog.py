"""Persistência do catálogo descoberto, isolada da camada de UI/IPC.

O módulo recebe as operações de armazenamento e sincronização por injeção de
dependência. Assim descoberta de modelos não precisa conhecer ``Bridge`` nem
importar a camada de janela para atualizar os destinos conectados.
"""
from __future__ import annotations

from collections.abc import Callable


def persist_discovered_models(
    provider: dict,
    models: list,
    resolved_base_url: str = '',
    *,
    add_provider: Callable[..., object],
    sync_targets: Callable[[], object],
) -> int:
    """Replace a stale preset catalog with a deduplicated successful discovery."""
    if not provider or not models:
        return 0
    unique_models = []
    seen_ids = set()
    for model in models:
        model_id = model if isinstance(model, str) else (model or {}).get('id')
        model_id = str(model_id or '').strip()
        if model_id and model_id not in seen_ids:
            seen_ids.add(model_id)
            unique_models.append(model)
    if not unique_models:
        return 0
    add_provider(
        provider['name'],
        provider.get('base_url') or resolved_base_url,
        '',
        unique_models,
        auth=provider.get('auth'),
        protocol=provider.get('protocol'),
        env_key=provider.get('env_key'),
    )
    sync_targets()
    return len(unique_models)
