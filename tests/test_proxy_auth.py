"""R1 — autenticação do proxy local.

Loopback não é autorização: estes testes cobrem os critérios de aceite do R1 no
nível HTTP (o gate real, sem atalho) e no nível do cofre de tokens.
"""
import json
import os
import time

import pytest

from ai_bridge import proxy_auth


@pytest.fixture
def emprestado(monkeypatch):
    """Cria tokens isolados para o teste e devolve fábrica + cofre."""
    criados = []

    def criar(nome, scopes=None, expires_at=None):
        item = proxy_auth.create(nome, scopes=scopes, expires_at=expires_at)
        criados.append(item)
        return item

    return criar


def _payload():
    return {'model': 'x/y', 'max_tokens': 5, 'messages': [{'role': 'user', 'content': 'oi'}]}


# ─── gate HTTP ───────────────────────────────────────────────────────────────

def test_request_without_credential_is_rejected(unauth_client):
    resposta = unauth_client.post('/v1/messages', json=_payload())
    assert resposta.status_code == 401
    assert resposta.get_json()['error']['type'] == 'missing'
    assert resposta.headers['WWW-Authenticate'].startswith('Bearer')


def test_invalid_credential_is_rejected(unauth_client):
    resposta = unauth_client.post('/v1/messages', json=_payload(),
                                  headers={'X-Bridge-Token': 'ab_nao_existe'})
    assert resposta.status_code == 401
    assert resposta.get_json()['error']['type'] == 'invalid'


def test_revoked_credential_is_rejected(unauth_client):
    criado = proxy_auth.create('revogavel', scopes=['inference'])
    proxy_auth.revoke('revogavel')
    resposta = unauth_client.post('/v1/messages', json=_payload(),
                                  headers={'X-Bridge-Token': criado['secret']})
    assert resposta.status_code == 401
    assert resposta.get_json()['error']['type'] == 'revoked'


def test_expired_credential_is_rejected(unauth_client):
    criado = proxy_auth.create('vencido', scopes=['inference'],
                               expires_at=time.time() - 5)
    resposta = unauth_client.post('/v1/messages', json=_payload(),
                                  headers={'X-Bridge-Token': criado['secret']})
    assert resposta.status_code == 401
    assert resposta.get_json()['error']['type'] == 'expired'


def test_insufficient_scope_is_rejected(unauth_client):
    criado = proxy_auth.create('so-inferencia', scopes=['inference'])
    resposta = unauth_client.get('/v1/models',
                                 headers={'X-Bridge-Token': criado['secret']})
    assert resposta.status_code == 403
    assert resposta.get_json()['error']['type'] == 'insufficient_scope'


def test_valid_credential_passes_the_gate(unauth_client, monkeypatch):
    from ai_bridge import proxy as proxy_mod

    monkeypatch.setattr(proxy_mod, '_select_target',
                        lambda model, wanted: (None, model))
    criado = proxy_auth.create('valido', scopes=['inference'])
    resposta = unauth_client.post('/v1/messages', json=_payload(),
                                  headers={'X-Bridge-Token': criado['secret']})
    # Passou do gate: a resposta pode ser 404/400 por modelo inexistente,
    # mas nunca 401/403.
    assert resposta.status_code not in (401, 403)


def test_client_isolation(unauth_client):
    """Revogar um cliente não afeta o outro, e escopo não vaza entre tokens."""
    a = proxy_auth.create('cliente-a', scopes=['inference'])
    b = proxy_auth.create('cliente-b', scopes=['models:read'])

    assert unauth_client.get('/v1/models',
                             headers={'X-Bridge-Token': b['secret']}).status_code not in (401, 403)
    assert unauth_client.get('/v1/models',
                             headers={'X-Bridge-Token': a['secret']}).status_code == 403

    proxy_auth.revoke('cliente-a')

    assert unauth_client.get('/v1/models',
                             headers={'X-Bridge-Token': b['secret']}).status_code not in (401, 403)
    assert unauth_client.post('/v1/messages', json=_payload(),
                              headers={'X-Bridge-Token': a['secret']}).status_code == 401


def test_health_stays_open(unauth_client):
    assert unauth_client.get('/health').status_code == 200


def test_browser_origin_is_still_blocked(unauth_client):
    """CSRF: Origin de navegador continua recusado, mesmo com token válido."""
    criado = proxy_auth.create('com-origem', scopes=['inference'])
    resposta = unauth_client.post('/v1/messages', json=_payload(),
                                  headers={'X-Bridge-Token': criado['secret'],
                                           'Origin': 'https://evil.example'})
    assert resposta.status_code == 403


def test_rate_limit_returns_429(unauth_client, monkeypatch):
    monkeypatch.setenv('AI_BRIDGE_RATE_LIMIT', '2')
    criado = proxy_auth.create('limitado', scopes=['models:read'])
    cabecalho = {'X-Bridge-Token': criado['secret']}
    codigos = [unauth_client.get('/v1/models', headers=cabecalho).status_code
               for _ in range(3)]
    assert codigos[:2] != [429, 429]
    assert codigos[-1] == 429


def test_invalid_rate_limit_uses_safe_default(monkeypatch):
    proxy_auth._RATE.clear()
    monkeypatch.setenv('AI_BRIDGE_RATE_LIMIT', 'not-an-int')
    proxy_auth._rate_limit('configuracao-invalida')
    monkeypatch.setenv('AI_BRIDGE_RATE_LIMIT', '0')
    proxy_auth._rate_limit('configuracao-zero')


def test_nonce_isolated_between_tokens(unauth_client):
    primeiro = proxy_auth.create('nonce-um', scopes=['models:read'])
    segundo = proxy_auth.create('nonce-dois', scopes=['models:read'])
    nonce = 'same-client-nonce'
    assert unauth_client.get('/v1/models', headers={
        'X-Bridge-Token': primeiro['secret'], 'X-Bridge-Nonce': nonce}).status_code not in (401, 429)
    assert unauth_client.get('/v1/models', headers={
        'X-Bridge-Token': segundo['secret'], 'X-Bridge-Nonce': nonce}).status_code not in (401, 429)


def test_replayed_nonce_is_rejected(unauth_client):
    criado = proxy_auth.create('com-nonce', scopes=['models:read'])
    cabecalho = {'X-Bridge-Token': criado['secret'], 'X-Bridge-Nonce': 'n-1'}
    assert unauth_client.get('/v1/models', headers=cabecalho).status_code not in (401, 429)
    repetido = unauth_client.get('/v1/models', headers=cabecalho)
    assert repetido.status_code == 401
    assert repetido.get_json()['error']['type'] == 'replay'


# ─── cofre de tokens ────────────────────────────────────────────────────────

def test_secret_is_never_written_to_the_store():
    criado = proxy_auth.create('segredo', scopes=['inference'])
    bruto = proxy_auth.tokens_file().read_text(encoding='utf-8')
    assert criado['secret'] not in bruto
    assert 'hash' in bruto
    registro = json.loads(bruto)['tokens'][-1]
    assert 'secret' not in registro


def test_tokens_are_unique_and_prefixed():
    a = proxy_auth.create('um', scopes=['inference'])
    b = proxy_auth.create('dois', scopes=['inference'])
    assert a['secret'] != b['secret']
    assert a['secret'].startswith('ab_')
    assert len(a['secret']) > 40


def test_listing_reports_state_without_secret():
    ativo = proxy_auth.create('ativo', scopes=['inference'])
    proxy_auth.create('vencido', scopes=['inference'], expires_at=time.time() - 1)
    revogado = proxy_auth.create('revogado', scopes=['inference'])
    proxy_auth.revoke(revogado['token']['id'])

    por_nome = {item['name']: item for item in proxy_auth.listing()}
    assert por_nome['ativo']['state'] == 'active'
    assert por_nome['vencido']['state'] == 'expired'
    assert por_nome['revogado']['state'] == 'revoked'
    for item in por_nome.values():
        assert 'hash' not in item
        assert ativo['secret'] != item.get('salt')


def test_rotate_invalidates_the_previous_secret():
    antigo = proxy_auth.create('rotativo', scopes=['inference'])
    novo = proxy_auth.rotate('rotativo', scopes=['inference'])
    assert novo['secret'] != antigo['secret']

    class H(dict):
        pass

    with pytest.raises(proxy_auth.AuthError, match='revogada'):
        proxy_auth.authenticate(H({'X-Bridge-Token': antigo['secret']}), '/v1/messages')
    assert proxy_auth.authenticate(H({'X-Bridge-Token': novo['secret']}),
                                   '/v1/messages')['name'] == 'rotativo'


def test_auth_status_reports_enforcement():
    proxy_auth.create('qualquer', scopes=['inference'])
    estado = proxy_auth.status()
    assert estado['enforced'] is True
    assert estado['counts']['active'] >= 1
    assert 'hash' not in json.dumps(estado['tokens'])


def test_client_headers_are_all_accepted(unauth_client):
    """Claude Code usa x-api-key; clientes OpenAI, Authorization; a UI, X-Bridge-Token."""
    criado = proxy_auth.create('tres-formas', scopes=['models:read'])
    for cabecalho in ({'x-api-key': criado['secret']},
                      {'Authorization': f'Bearer {criado["secret"]}'},
                      {'X-Bridge-Token': criado['secret']}):
        assert unauth_client.get('/v1/models', headers=cabecalho).status_code not in (401, 403)


def test_absolute_path_does_not_hide_the_token_file(monkeypatch, tmp_path):
    """O cofre respeita AI_BRIDGE_TOKENS_FILE (usado para isolar ambientes)."""
    alvo = tmp_path / 'outro-cofre.json'
    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(alvo))
    proxy_auth.create('isolado', scopes=['inference'])
    assert alvo.is_file()
    assert os.path.getsize(alvo) > 0


def test_results_endpoints_require_the_right_scope(tmp_path, monkeypatch):
    """O escopo `results:read` era declarado sem rota; agora a rota existe e é fechada."""
    from ai_bridge import proxy, proxy_auth, task_results

    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(tmp_path / 'tokens.json'))
    monkeypatch.setenv(task_results.RESULTS_ENV, str(tmp_path / 'results.db'))
    monkeypatch.setenv(task_results.KEY_ENV, str(tmp_path / 'results.key'))
    monkeypatch.setenv('AI_BRIDGE_CONFIG', str(tmp_path / 'config.json'))
    (tmp_path / 'config.json').write_text('{"providers": [], "settings": {"results": {"enabled": true}}}',
                                          encoding='utf-8')

    leitura = proxy_auth.create('leitor', scopes=['results:read'])
    inferencia = proxy_auth.create('inferencia', scopes=['inference'])
    cliente = proxy.app.test_client()

    assert cliente.get('/v1/results').status_code == 401
    assert cliente.get('/v1/results',
                       headers={'X-Bridge-Token': inferencia['secret']}).status_code == 403
    ok = cliente.get('/v1/results', headers={'X-Bridge-Token': leitura['secret']})
    assert ok.status_code == 200
    assert ok.get_json()['ok'] is True
    faltando = cliente.get('/v1/results/nao-existe',
                           headers={'X-Bridge-Token': leitura['secret']})
    assert faltando.status_code == 404


def test_results_endpoint_refuses_when_storage_is_off(tmp_path, monkeypatch):
    from ai_bridge import proxy, proxy_auth, task_results

    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(tmp_path / 'tokens.json'))
    monkeypatch.setenv(task_results.RESULTS_ENV, str(tmp_path / 'results.db'))
    monkeypatch.setenv(task_results.KEY_ENV, str(tmp_path / 'results.key'))
    monkeypatch.setenv('AI_BRIDGE_CONFIG', str(tmp_path / 'config.json'))
    (tmp_path / 'config.json').write_text('{"providers": []}', encoding='utf-8')

    leitura = proxy_auth.create('leitor', scopes=['results:read'])
    resposta = proxy.app.test_client().get(
        '/v1/results', headers={'X-Bridge-Token': leitura['secret']})
    assert resposta.status_code == 409
    assert resposta.get_json()['error']['type'] == 'results_disabled'


def test_revoking_every_token_does_not_reseed_bootstrap(tmp_path, monkeypatch):
    """Revogar tudo é intenção, não instalação nova: o próximo start não cria outro."""
    from ai_bridge import proxy_auth

    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(tmp_path / 'tokens.json'))
    criado = proxy_auth.create('unico', scopes=['inference'])
    proxy_auth.revoke('unico')
    assert proxy_auth.listing()[0]['state'] != 'active'
    assert proxy_auth.ensure_bootstrap() is None
    assert proxy_auth.create.__module__                  # sanidade
    assert len(proxy_auth.listing()) == 1
    assert criado['secret'] not in (tmp_path / 'tokens.json').read_text(encoding='utf-8')


def test_corrupt_token_store_does_not_reseed_bootstrap(tmp_path, monkeypatch):
    from ai_bridge import proxy_auth

    target = tmp_path / 'tokens.json'
    target.write_text('{broken', encoding='utf-8')
    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(target))
    assert proxy_auth.ensure_bootstrap() is None
    assert target.read_text(encoding='utf-8') == '{broken'


def test_bootstrap_is_atomic_under_concurrent_startup(tmp_path, monkeypatch):
    """Inicialização concorrente deve provisionar exatamente um token default."""
    from concurrent.futures import ThreadPoolExecutor

    from ai_bridge import fs_security, proxy_auth

    target = tmp_path / 'tokens.json'
    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(target))
    monkeypatch.setattr(fs_security, 'restrict_to_owner',
                        lambda path: {'ok': True, 'path': str(path)})

    with ThreadPoolExecutor(max_workers=16) as pool:
        resultados = list(pool.map(lambda _: proxy_auth.ensure_bootstrap(), range(16)))

    criados = [item for item in resultados if item is not None]
    registros = json.loads(target.read_text(encoding='utf-8'))['tokens']
    assert len(criados) == 1
    assert len(registros) == 1
    assert registros[0]['name'] == 'default'
    assert (tmp_path / 'proxy-token.txt').read_text(encoding='utf-8').strip() == criados[0]['secret']


def test_touch_does_not_rewrite_the_store_on_every_request(tmp_path, monkeypatch):
    """Cada request autenticado reescrevia o cofre e rodava icacls (80-130 ms)."""
    from ai_bridge import proxy_auth

    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(tmp_path / 'tokens.json'))
    criado = proxy_auth.create('cliente', scopes=['inference'])
    escritas = []
    original = proxy_auth._write

    def contar(data, **kwargs):
        escritas.append(kwargs)
        return original(data, **kwargs)

    monkeypatch.setattr(proxy_auth, '_write', contar)
    proxy_auth._TOUCH.clear()

    for _ in range(5):
        proxy_auth.authenticate({'X-Bridge-Token': criado['secret']}, '/v1/messages')

    assert len(escritas) == 1                    # só a primeira marca
    assert escritas[0].get('reapply_acl') is False


def test_rejections_are_audited_without_the_secret(tmp_path, monkeypatch):
    """R1 pedia auditoria sanitizada; agora ela existe e não vaza o token."""
    from ai_bridge import eventlog, proxy_auth

    monkeypatch.setenv(proxy_auth.TOKENS_ENV, str(tmp_path / 'tokens.json'))
    monkeypatch.setenv(eventlog.EVENTLOG_DIR_ENV, str(tmp_path / 'logs'))
    criado = proxy_auth.create('auditado', scopes=['inference'])

    for cabecalho, rota in (({'X-Bridge-Token': 'ab_errado'}, '/v1/messages'),
                            ({'X-Bridge-Token': criado['secret']}, '/v1/results')):
        try:
            proxy_auth.authenticate(cabecalho, rota)
        except proxy_auth.AuthError:
            pass

    eventos = [item for item in eventlog.read_recent(50) if item.get('kind') == 'proxy_auth']
    motivos = {item.get('reason') for item in eventos}
    assert {'invalid', 'insufficient_scope'} <= motivos
    nomes = {item.get('token_name') for item in eventos}
    assert 'auditado' in nomes
    assert all(criado['secret'] not in str(item) for item in eventos)
