"""Guarda de URL usada ao abrir links no navegador do sistema (achado A3).

O código anterior aceitava qualquer coisa que começasse com o prefixo, o que
deixa passar ``https://github.com/org/repo-evil`` e esquemas como
``javascript:``. Estes testes fixam o comportamento correto.
"""
import pytest

from ai_bridge.bridge import Bridge, _is_allowed_browser_url


@pytest.mark.parametrize('url', [
    'https://github.com/LMPrado-DZ23/ai-bridge',
    'https://github.com/LMPrado-DZ23/ai-bridge/',
    'https://github.com/LMPrado-DZ23/ai-bridge/pull/2',
    'https://chromewebstore.google.com/detail/abc',
    'https://chromewebstore.google.com/',
])
def test_allowed_external_urls(url):
    assert _is_allowed_browser_url(url, allow_local=False) is True


@pytest.mark.parametrize('url', [
    'https://github.com.evil.com/LMPrado-DZ23/ai-bridge',   # host diferente
    'https://github.com/LMPrado-DZ23/ai-bridge-evil',       # prefixo sem fronteira
    'https://github.com/LMPrado-DZ23/ai-bridgex/pull/2',
    'https://github.com/outra-org/ai-bridge',
    'https://evil.com/https://github.com/LMPrado-DZ23/ai-bridge',
    'javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'file:///C:/Windows/System32/calc.exe',
    'https://user:pass@github.com/LMPrado-DZ23/ai-bridge',
    '',
    'not a url',
])
def test_rejected_external_urls(url):
    assert _is_allowed_browser_url(url, allow_local=False) is False


@pytest.mark.parametrize('url', [
    'http://127.0.0.1:54545/callback',
    'http://localhost:1455/auth/callback',
    'http://[::1]:8080/x',
    'https://github.com/LMPrado-DZ23/ai-bridge',
])
def test_local_mode_allows_loopback_and_approved(url):
    assert _is_allowed_browser_url(url, allow_local=True) is True


@pytest.mark.parametrize('url', [
    'http://example.com/x',                # http remoto continua proibido
    'http://127.0.0.1.evil.com:80/x',      # host não é loopback
    'javascript:alert(1)',
])
def test_local_mode_still_rejects_remote_http(url):
    assert _is_allowed_browser_url(url, allow_local=True) is False


def test_open_url_refuses_before_touching_the_browser(monkeypatch):
    opened = []
    monkeypatch.setattr('ai_bridge.bridge.webbrowser.open', lambda url: opened.append(url))
    result = Bridge().open_url('javascript:alert(1)')
    assert result['ok'] is False
    assert opened == []


def test_open_url_opens_an_allowed_local_url(monkeypatch):
    opened = []
    monkeypatch.setattr('ai_bridge.bridge.webbrowser.open', lambda url: opened.append(url))
    result = Bridge().open_url('http://127.0.0.1:54545/callback?code=x')
    assert result['ok'] is True
    assert opened == ['http://127.0.0.1:54545/callback?code=x']


def test_open_external_uses_the_same_guard(monkeypatch):
    opened = []
    monkeypatch.setattr('ai_bridge.bridge.webbrowser.open', lambda url: opened.append(url))
    assert Bridge().open_external('https://github.com/LMPrado-DZ23/ai-bridge-x')['ok'] is False
    assert Bridge().open_external('https://github.com/LMPrado-DZ23/ai-bridge')['ok'] is True
    assert opened == ['https://github.com/LMPrado-DZ23/ai-bridge']
