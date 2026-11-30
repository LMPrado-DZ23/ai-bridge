"""Global test isolation: never touch the user's real AI Bridge config or keyring."""
import pytest

from ai_bridge import config, eventlog


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path, monkeypatch):
    config_dir = tmp_path / '.ai-bridge'
    monkeypatch.setattr(config, 'CONFIG_DIR', config_dir)
    monkeypatch.setattr(config, 'CONFIG_FILE', config_dir / 'config.json')
    # Keys live in the OS keyring; tests never read or write it.
    monkeypatch.setattr(config, '_set_key', lambda *args, **kwargs: None)
    monkeypatch.setattr(config, '_delete_key', lambda *args, **kwargs: None)
    monkeypatch.setattr(config, '_get_key', lambda *args, **kwargs: '')
    # The proxy appends request events; keep them out of the real user log.
    monkeypatch.setattr(eventlog, 'LOG_DIR', tmp_path / 'logs')
    # Política de execução: sem isto a suíte lê o execution-policy.json REAL do
    # usuário e 9 testes que esperam execução desligada falham (aconteceu quando
    # uma política foi criada de verdade na máquina).
    monkeypatch.setenv('AI_BRIDGE_POLICY_FILE', str(tmp_path / 'execution-policy.json'))
    monkeypatch.setenv('AI_BRIDGE_JOBS_DB', str(tmp_path / 'jobs.db'))
    # Cache de versoes dos agentes: sem isolar, um teste enxerga o cache do outro.
    monkeypatch.setenv('AI_BRIDGE_VERSION_CACHE', str(tmp_path / 'agent-versions.json'))
    # Varredura automática de CLIs: desligada nos testes (depende da máquina).
    monkeypatch.setenv('AI_BRIDGE_AGENT_AUTOSCAN', '0')
    from ai_bridge import runtime as _runtime

    _runtime.reset_cache()
    yield
    _runtime.reset_cache()
