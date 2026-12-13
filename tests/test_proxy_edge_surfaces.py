"""Additional contract coverage for proxy validation and OAuth callback."""
from unittest.mock import patch

import pytest

from ai_bridge.proxy import app as proxy_app


@pytest.fixture
def client(api_token):
    proxy_app.config['TESTING'] = True
    with proxy_app.test_client() as client:
        client.environ_base['HTTP_X_BRIDGE_TOKEN'] = api_token
        yield client


def test_oauth_callback_cancel_and_success(client):
    cancelled = client.get('/oauth/callback?error=access_denied')
    assert cancelled.status_code == 400
    assert 'Login cancelado' in cancelled.get_data(as_text=True)

    with patch('ai_bridge.oauth_login.complete') as complete:
        success = client.get('/oauth/callback?state=s&code=c')
    assert success.status_code == 200
    complete.assert_called_once_with('s', 'c')


def test_protocol_validation_returns_protocol_specific_errors(client):
    anthropic = client.post('/v1/messages', data='{}', content_type='application/json')
    assert anthropic.status_code == 400
    assert anthropic.get_json()['type'] == 'error'
    assert anthropic.get_json()['error']['type'] == 'invalid_request_error'

    responses = client.post('/v1/responses', data='{}', content_type='application/json')
    assert responses.status_code == 400
    assert responses.get_json()['error']['code'] == 'invalid_request'

    invalid = client.post('/v1/chat/completions', data='not-json',
                          content_type='application/json')
    assert invalid.status_code == 400
    assert invalid.get_json()['error']['type'] == 'invalid_request_error'


def test_results_disabled_is_explicit(client, monkeypatch):
    monkeypatch.setattr('ai_bridge.task_results.enabled', lambda: False)
    response = client.get('/v1/results')
    assert response.status_code == 409
    assert response.get_json()['error']['type'] == 'results_disabled'
