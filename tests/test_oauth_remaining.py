"""Edge coverage for OAuth storage and refresh without live credentials."""
import json
import time

import httpx
import pytest

from ai_bridge import oauth


def test_safe_url_and_jwt_malformed_inputs():
    for value in ("https://", "https://user:pass@example.com", "file://host/path"):
        with pytest.raises(oauth.DestinationError):
            oauth.safe_base_url(value)
    assert oauth._jwt_exp("bad") == 0.0
    assert oauth._account_id_from_jwt("bad") == ""
    assert oauth._dig({}, "a.b", "fallback") == "fallback"


@pytest.mark.parametrize('value', (
    'http://localhost:11434/v1',
    'http://127.0.0.1:11434/v1',
    'http://[::1]:11434/v1',
))
def test_safe_url_allows_loopback_http(value):
    assert oauth.safe_base_url(value) == value


@pytest.mark.parametrize('value', (
    'http://remote.example/v1',
    'http://192.0.2.10/v1',
))
def test_safe_url_rejects_remote_http(value):
    with pytest.raises(oauth.DestinationError, match='HTTP sem TLS'):
        oauth.safe_base_url(value)


def test_safe_url_allows_remote_https():
    assert oauth.safe_base_url('https://provider.example/v1') == 'https://provider.example/v1'


def test_base_source_refresh_failure_modes(monkeypatch):
    source = oauth.OAuthSource()
    assert source.refresh(oauth.Token("a")) is None
    source.token_url = "https://auth.example/token"
    source.client_id = "cid"
    monkeypatch.setattr(oauth.httpx, "post", lambda *a, **kw: httpx.Response(503, text="no"))
    assert source.refresh(oauth.Token("a", refresh_token="r")) is None


def test_base_source_refresh_success_and_exchange_failures(monkeypatch):
    source = oauth.OAuthSource()
    source.token_url = "https://auth.example/token"
    source.client_id = "cid"
    monkeypatch.setattr(oauth.httpx, "post", lambda *a, **kw: httpx.Response(
        200, json={"access_token": "new", "refresh_token": "next"}))
    token = source.refresh(oauth.Token("old", refresh_token="r", account_id="a"))
    assert token.access_token == "new" and token.account_id == "a"
    monkeypatch.setattr(oauth.httpx, "post", lambda *a, **kw: httpx.Response(400, text="no"))
    with pytest.raises(ValueError):
        oauth.exchange_code(source, code="c", verifier="v", redirect_uri="http://localhost/cb")
    monkeypatch.setattr(oauth.httpx, "post", lambda *a, **kw: httpx.Response(200, text="bad"))
    assert source.refresh(oauth.Token("a", refresh_token="r")) is None
    monkeypatch.setattr(oauth.httpx, "post", lambda *a, **kw: httpx.Response(200, json={}))
    assert source.refresh(oauth.Token("a", refresh_token="r")) is None


@pytest.mark.parametrize("source_name,env_name,payload", [
    ("codex", "CODEX_HOME", {"auth_mode": "other", "tokens": {"access_token": "x"}}),
    ("gemini", "AI_BRIDGE_GEMINI_CREDENTIALS", {"refresh_token": "r"}),
    ("gcloud", "AI_BRIDGE_GCLOUD_ADC", {"type": "bad"}),
])
def test_sources_reject_incomplete_files(tmp_path, monkeypatch, source_name, env_name, payload):
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(payload), "utf-8")
    monkeypatch.setenv(env_name, str(path))
    assert oauth.SOURCES[source_name].load() is None


def test_gemini_save_and_default_credentials(tmp_path, monkeypatch):
    path = tmp_path / "gemini.json"
    monkeypatch.setenv("AI_BRIDGE_GEMINI_CREDENTIALS", str(path))
    source = oauth.SOURCES["gemini"]
    source.save(oauth.Token("at", refresh_token="rt", expires_at=time.time() + 30))
    data = json.loads(path.read_text("utf-8"))
    assert data["access_token"] == "at" and data["refresh_token"] == "rt"
    monkeypatch.setenv("AI_BRIDGE_GEMINI_CLIENT_ID", "custom")
    assert source.default_client_id() == "custom"


def test_copilot_env_precedes_file_and_headers(tmp_path, monkeypatch):
    path = tmp_path / "hosts.yml"
    path.write_text("github.com:\n  oauth_token: file-token\n", "utf-8")
    monkeypatch.setenv("AI_BRIDGE_GH_HOSTS", str(path))
    monkeypatch.setenv("GH_TOKEN", "env-token")
    source = oauth.SOURCES["copilot"]
    token = source.load()
    assert token.access_token == "env-token"
    assert source.headers(token)["Copilot-Integration-Id"] == "vscode-chat"


def test_resolve_cookie_env_and_invalid_oauth_source(monkeypatch):
    monkeypatch.setenv("COOKIE_TEST", "cookie-value")
    result = oauth.resolve({"name": "C", "base_url": "http://127.0.0.1/v1",
                            "auth": {"kind": "cookie", "header": "X-Cookie"},
                            "env_key": "COOKIE_TEST"})
    assert result.headers["X-Cookie"] == "cookie-value"
    with pytest.raises(ValueError):
        oauth.resolve({"name": "bad", "auth": {"kind": "oauth", "source": "nope"}})


def test_status_unknown_oauth_and_cookie_status(monkeypatch):
    assert oauth.status({"auth": {"kind": "cookie"}})["has_cookie"] is False
    status = oauth.status({"name": "bad", "auth": {"kind": "oauth", "source": "nope"}})
    assert status["connected"] is False and "desconhecida" in status["error"]


def test_claude_and_gemini_alternate_shapes_and_expiry(tmp_path, monkeypatch):
    claude = tmp_path / "claude.json"
    monkeypatch.setenv("AI_BRIDGE_CLAUDE_CREDENTIALS", str(claude))
    claude.write_text(json.dumps({"access_token": "flat", "refresh_token": "r",
                                  "expires_at": time.time() + 100}), "utf-8")
    token = oauth.SOURCES["claude"].load()
    assert token.access_token == "flat" and token.refresh_token == "r"
    gemini = tmp_path / "gemini.json"
    monkeypatch.setenv("AI_BRIDGE_GEMINI_CREDENTIALS", str(gemini))
    gemini.write_text(json.dumps({"access_token": "g", "expiry_date": int(time.time() + 100)}),
                      "utf-8")
    assert oauth.SOURCES["gemini"].load().access_token == "g"


def test_huggingface_and_copilot_empty_or_unmatched(tmp_path, monkeypatch):
    hf = tmp_path / "hf"
    hf.write_text("\n", "utf-8")
    monkeypatch.setenv("AI_BRIDGE_HF_TOKEN_FILE", str(hf))
    assert oauth.SOURCES["huggingface"].load() is None
    hosts = tmp_path / "hosts"
    hosts.write_text("github.com:\n  user: nobody\n", "utf-8")
    monkeypatch.setenv("AI_BRIDGE_GH_HOSTS", str(hosts))
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert oauth.SOURCES["copilot"].load() is None
