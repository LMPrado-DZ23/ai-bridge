"""Global test isolation: never touch the user's real AI Bridge config or keyring."""
import os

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
    # A pasta do log passou a ser resolvida em log_dir() (env > config), então o
    # isolamento é por variável de ambiente, não por atributo de módulo.
    monkeypatch.setenv(eventlog.EVENTLOG_DIR_ENV, str(tmp_path / 'logs'))
    # Política de execução: sem isto a suíte lê o execution-policy.json REAL do
    # usuário e 9 testes que esperam execução desligada falham (aconteceu quando
    # uma política foi criada de verdade na máquina).
    monkeypatch.setenv('AI_BRIDGE_POLICY_FILE', str(tmp_path / 'execution-policy.json'))
    monkeypatch.setenv('AI_BRIDGE_JOBS_DB', str(tmp_path / 'jobs.db'))
    # Cache de versoes dos agentes: sem isolar, um teste enxerga o cache do outro.
    monkeypatch.setenv('AI_BRIDGE_VERSION_CACHE', str(tmp_path / 'agent-versions.json'))
    # Handoffs são dados de teste; nunca devem cair no perfil real do usuário.
    monkeypatch.setenv('AI_BRIDGE_HANDOFF_DIR', str(tmp_path / 'handoffs'))
    # Varredura automática de CLIs: desligada nos testes (depende da máquina).
    monkeypatch.setenv('AI_BRIDGE_AGENT_AUTOSCAN', '0')
    # R1: o cofre de tokens do proxy fica isolado e a suíte usa um token REAL
    # (hash, escopo e rate limit são exercitados de verdade; só o cabeçalho é
    # injetado nos fixtures de cliente legados).
    monkeypatch.setenv('AI_BRIDGE_TOKENS_FILE', str(tmp_path / 'proxy-tokens.json'))
    from ai_bridge import proxy_auth as _proxy_auth

    _suite_token = _proxy_auth.create('tests', scopes=list(_proxy_auth.SCOPES))
    monkeypatch.setenv('AI_BRIDGE_TEST_TOKEN', _suite_token['secret'])
    # Conveniência de harness (NÃO existe em produção): qualquer test_client do app
    # já sai com o token da suíte. Testes de autenticação ligam
    # AI_BRIDGE_TEST_NO_AUTH=1 para receber um cliente sem credencial.
    from ai_bridge import proxy as _proxy

    _real_test_client = _proxy.app.test_client

    def _client_with_token(*args, **kwargs):
        client = _real_test_client(*args, **kwargs)
        if os.environ.get('AI_BRIDGE_TEST_NO_AUTH') != '1':
            client.environ_base['HTTP_X_BRIDGE_TOKEN'] = _suite_token['secret']
        return client

    monkeypatch.setattr(_proxy.app, 'test_client', _client_with_token)
    from ai_bridge import runtime as _runtime

    _runtime.reset_cache()
    yield
    _runtime.reset_cache()


@pytest.fixture
def api_token():
    """Token real do AI Bridge criado pelo fixture de isolamento."""
    return os.environ.get('AI_BRIDGE_TEST_TOKEN', '')


@pytest.fixture
def unauth_client(monkeypatch):
    """Cliente sem credencial — para os testes de R1 (401/403)."""
    from ai_bridge import proxy as _proxy

    monkeypatch.setenv('AI_BRIDGE_TEST_NO_AUTH', '1')
    _proxy.app.config['TESTING'] = True
    return _proxy.app.test_client()
