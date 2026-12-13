"""Mensagens de erro de OAuth distinguem sessão ausente de sessão expirada."""


def test_expired_refresh_is_reported_as_expired_not_missing(monkeypatch):
    from ai_bridge import oauth

    class ExpiredSource:
        name = 'claude'
        login_hint = 'Rode `claude` para entrar de novo.'

        def load(self):
            class Token:
                access_token = 'velho'
                refresh_token = 'invalido'

                def expired(self):
                    return True
            return Token()

        def refresh(self, *a, **k):
            return None

    monkeypatch.setattr(oauth, 'SOURCES', {'claude': ExpiredSource()})
    monkeypatch.setattr(oauth, '_CACHE', {}, raising=False)
    provider = {'name': 'claude', 'base_url': 'https://api.anthropic.com/v1',
                'auth': {'kind': 'oauth', 'source': 'claude'}}
    try:
        oauth.resolve(provider)
    except oauth.MissingCredentials as exc:
        assert exc.reason == 'expired'
        assert 'expirou' in str(exc)
        assert 'não encontrada' not in str(exc)
    else:
        raise AssertionError('esperava MissingCredentials')
