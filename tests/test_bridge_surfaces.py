"""Coverage for the remaining desktop bridge surfaces.

These tests exercise the JS-facing orchestration without touching the user's
configuration, keyring, clients or external providers.
"""
from types import SimpleNamespace
from unittest.mock import Mock

from ai_bridge import bridge as bridge_module
from ai_bridge.bridge import Bridge


def test_settings_and_window_geometry_paths(monkeypatch):
    app = Bridge()
    window = Mock(x=12, y=20, width=800, height=600)
    app.set_window(window)
    monkeypatch.setattr(bridge_module.cfg, "get_settings", lambda: {
        "close_to_tray": False, "start_with_windows": False,
    })
    monkeypatch.setattr(bridge_module.cfg, "update_settings", lambda **kw: kw)
    monkeypatch.setattr(bridge_module, "_autostart_enabled", lambda: False)
    monkeypatch.setattr(bridge_module, "_set_autostart", lambda enabled: {
        "ok": True, "enabled": enabled,
    })

    assert app.set_setting("unknown", True)["ok"] is False
    assert app.set_setting("close_to_tray", True)["ok"] is True
    assert app.set_window_geometry(4, 5, 100, 100) == {
        "ok": True, "x": 4, "y": 5, "width": 560, "height": 480,
    }
    assert app.get_window_geometry()["width"] == 800
    assert app.maximize_window()["state"] == "maximized"
    assert app.maximize_window()["state"] == "normal"
    window.maximize.assert_called_once_with()
    window.restore.assert_called_once_with()


def test_open_url_allows_approved_and_rejects_untrusted(monkeypatch):
    opened = []
    monkeypatch.setattr(bridge_module.webbrowser, "open", lambda url: opened.append(url))
    app = Bridge()
    assert app.open_url("https://github.com/LMPrado-DZ23/ai-bridge")["ok"] is True
    assert app.open_url("http://127.0.0.1:58139/healthz")["ok"] is True
    assert app.open_url("https://evil.example/steal")["ok"] is False
    assert opened == [
        "https://github.com/LMPrado-DZ23/ai-bridge",
        "http://127.0.0.1:58139/healthz",
    ]


def test_provider_diagnostics_distinguishes_oauth_key_and_env(monkeypatch):
    token = SimpleNamespace(expires_at=0, expired=lambda: False)
    source = SimpleNamespace(load=lambda: token)
    providers = [
        {"name": "Codex", "base_url": "https://codex.example/v1",
         "protocol": "responses", "models": [{"id": "m"}],
         "auth": {"kind": "oauth", "source": "codex"}},
        {"name": "OpenAI", "base_url": "https://api.openai.com/v1",
         "protocol": "chat", "models": [], "env_key": "OPENAI_API_KEY"},
        {"name": "DeepSeek", "base_url": "https://api.deepseek.com/v1",
         "protocol": "chat", "models": []},
    ]
    monkeypatch.setattr(bridge_module.cfg, "get_providers", lambda: providers)
    monkeypatch.setattr(bridge_module.cfg, "get_api_key",
                        lambda name: "key" if name == "DeepSeek" else "")
    monkeypatch.setenv("OPENAI_API_KEY", "present")
    monkeypatch.setattr(bridge_module.oauth, "is_oauth",
                        lambda item: item.get("auth", {}).get("kind") == "oauth")
    monkeypatch.setattr(bridge_module.oauth, "get_source", lambda _: source)

    rows = Bridge().provider_diagnostics()["providers"]
    assert [row["credential"] for row in rows] == [
        "válida", "variável OPENAI_API_KEY", "chave no keyring"
    ]
    assert rows[0]["request_url"].endswith("/responses")


def test_detected_sessions_does_not_expose_tokens(monkeypatch):
    token = SimpleNamespace(refresh_token="secret-refresh")
    source = SimpleNamespace(label="Codex", default_base_url="https://example/v1",
                             default_protocol="responses", load=lambda: token)
    monkeypatch.setattr(bridge_module.oauth, "SOURCES", {"codex": source})
    result = Bridge().detected_sessions()
    assert result["ok"] is True
    assert result["sessions"] == [{
        "source": "codex", "label": "Codex", "base_url": "https://example/v1",
        "protocol": "responses", "has_refresh": True,
    }]
    assert "secret-refresh" not in str(result)


def test_create_provider_from_session_handles_missing_and_imports_cli_models(monkeypatch):
    class MissingSource:
        label = "Codex"
        login_hint = "codex login"

        def load(self):
            return None

    monkeypatch.setattr(bridge_module.oauth, "get_source", lambda _: MissingSource())
    missing = Bridge().create_provider_from_session("codex")
    assert missing["ok"] is False
    assert "sem sessão" in missing["error"]

    source = SimpleNamespace(name="codex", label="Codex", default_base_url="https://example/v1",
                             default_protocol="responses", default_models=(),
                             login_hint="codex login", load=lambda: object())
    monkeypatch.setattr(bridge_module.oauth, "get_source", lambda _: source)
    added = []
    monkeypatch.setattr(bridge_module.cfg, "add_provider",
                        lambda **kw: added.append(kw))
    monkeypatch.setattr(bridge_module.cfg, "get_provider",
                        lambda _: {"models": []})
    monkeypatch.setattr(Bridge, "fetch_models",
                        lambda self, **kw: {"ok": False, "error": "endpoint sem /models"})
    monkeypatch.setattr("ai_bridge.cli_models.models_for",
                        lambda _: [{"id": "codex-model", "label": "Codex model"}])

    result = Bridge().create_provider_from_session("codex")
    assert result["ok"] is True
    assert result["models"] == 1
    assert result["model_source"] == "cli-config"
    assert len(added) == 2


def test_catalog_presets_and_mcp_status(monkeypatch):
    monkeypatch.setattr("ai_bridge.mcp_server.catalog", lambda: {"ok": True, "tools": []})
    app = Bridge()
    assert app.get_catalog()["catalog"]
    assert app.get_presets()["presets"]
    assert app.get_mcp_status() == {"ok": True, "tools": []}


def test_workspace_and_auth_error_translation(monkeypatch):
    from ai_bridge import proxy_auth, workspaces

    monkeypatch.setattr(workspaces, "listing", lambda: [{"path": "C:/repo"}])
    monkeypatch.setattr(workspaces, "add", lambda path, label="": {
        "path": path, "label": label,
    })
    monkeypatch.setattr(workspaces, "remove", lambda path: None)
    monkeypatch.setattr(workspaces, "WorkspaceError", ValueError)
    app = Bridge()
    assert app.get_workspaces()["count"] == 1
    assert app.add_workspace("C:/repo", "Repo")["ok"] is True
    assert app.remove_workspace("C:/repo")["ok"] is True

    monkeypatch.setattr(proxy_auth, "status", lambda: {"ok": True, "tokens": []})
    monkeypatch.setattr(proxy_auth, "create",
                        lambda *args, **kwargs: {"name": "n", "secret": "one-time"})
    monkeypatch.setattr(proxy_auth, "revoke", lambda name: name == "n")
    monkeypatch.setattr(proxy_auth, "rotate",
                        lambda *args, **kwargs: {"name": "n", "secret": "rotated"})
    assert app.auth_status()["ok"] is True
    assert app.auth_create_token("n")["secret"] == "one-time"
    assert app.auth_revoke_token("n")["ok"] is True
    assert app.auth_rotate_token("n")["secret"] == "rotated"
