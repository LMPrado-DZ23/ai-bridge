"""Regression tests for provider validation in the desktop bridge."""
from unittest.mock import Mock

import httpx

from ai_bridge.bridge import Bridge


def test_resize_window_clamps_to_minimum_and_maximum():
    app = Bridge()
    window = Mock()
    app.set_window(window)

    result = app.resize_window(100, 100)

    assert result == {"ok": True, "width": 520, "height": 500}
    window.resize.assert_called_once_with(520, 500)

    result = app.resize_window(9000, 9000)

    assert result == {"ok": True, "width": 1600, "height": 1200}
    window.resize.assert_called_with(1600, 1200)


def test_resize_window_rejects_invalid_dimensions_without_crashing():
    app = Bridge()
    window = Mock()
    app.set_window(window)

    result = app.resize_window("invalid", 700)

    assert result == {"ok": False, "error": "Dimensões inválidas."}
    window.resize.assert_not_called()


def test_resize_window_reports_missing_window():
    result = Bridge().resize_window(680, 700)

    assert result == {"ok": False, "error": "Janela indisponível."}


def test_close_exits_instead_of_hiding_to_tray():
    app = Bridge()
    window = Mock()
    tray = Mock()
    app.set_window(window)
    app.set_tray(tray)

    result = app.close()

    assert result == {"ok": True, "closing": True}
    tray.stop.assert_called_once_with()
    window.destroy.assert_called_once_with()
    assert app._window is None
    assert app._tray is None


def test_close_to_tray_is_explicit_and_keeps_process_alive():
    app = Bridge()
    window = Mock()
    tray = Mock()
    app.set_window(window)
    app.set_tray(tray)

    result = app.close_to_tray()

    assert result == {"ok": True, "hidden": True}
    window.hide.assert_called_once_with()
    window.destroy.assert_not_called()


def test_test_provider_returns_model_count(monkeypatch):
    response = Mock()
    response.status_code = 200
    response.json.return_value = {
        "data": [{"id": "model-a"}, {"id": "model-b"}]
    }
    monkeypatch.setattr("ai_bridge.bridge.httpx.get", lambda *args, **kwargs: response)

    result = Bridge().test_provider("https://example.com/v1", "test-key")

    assert result["ok"] is True
    assert result["models"] == ["model-a", "model-b"]
    assert result["models_count"] == 2


def test_test_provider_persists_models_for_saved_provider(monkeypatch):
    response = Mock()
    response.status_code = 200
    response.json.return_value = {
        "data": [{"id": "fresh-model", "name": "Fresh Model"},
                 {"id": "fresh-model"}],
    }
    provider = {
        'name': 'DeepSeek', 'base_url': 'https://api.example.com/v1',
        'auth': {'kind': 'api_key'}, 'protocol': 'chat',
        'env_key': 'DEEPSEEK_API_KEY', 'models': [{'id': 'retired-model'}],
    }
    captured = {}
    monkeypatch.setattr("ai_bridge.bridge.httpx.get", lambda *args, **kwargs: response)
    monkeypatch.setattr("ai_bridge.bridge.cfg.get_provider", lambda name: provider)
    monkeypatch.setattr("ai_bridge.bridge.cfg.add_provider",
                        lambda *args, **kwargs: captured.update(args=args, kwargs=kwargs))
    monkeypatch.setattr(Bridge, '_sync_connected_targets', lambda self: None)

    result = Bridge().test_provider('', 'test-key', 'DeepSeek')

    assert result['ok'] is True
    assert result['models_saved'] == 1
    assert captured['args'][0] == 'DeepSeek'
    assert captured['args'][3] == [{'id': 'fresh-model', 'name': 'Fresh Model'}]
    assert captured['kwargs']['env_key'] == 'DEEPSEEK_API_KEY'


def test_test_provider_uses_saved_url_when_ui_sends_provider_name(monkeypatch):
    response = Mock()
    response.status_code = 200
    response.json.return_value = {"data": [{"id": "fresh-model"}]}
    provider = {
        'name': 'DeepSeek', 'base_url': 'https://api.example.com/v1',
        'auth': {'kind': 'api_key'}, 'models': [{'id': 'old-model'}],
    }
    calls = {}
    monkeypatch.setattr("ai_bridge.bridge.httpx.get",
                        lambda url, **kwargs: (calls.update(url=url) or response))
    monkeypatch.setattr("ai_bridge.bridge.cfg.get_provider", lambda name: provider)
    monkeypatch.setattr("ai_bridge.bridge.cfg.get_api_key", lambda name: 'stored-key')
    monkeypatch.setattr("ai_bridge.bridge.cfg.add_provider", lambda *args, **kwargs: None)
    monkeypatch.setattr(Bridge, '_sync_connected_targets', lambda self: None)

    result = Bridge().test_provider('', '', 'DeepSeek')

    assert result['ok'] is True
    assert calls['url'] == 'https://api.example.com/v1/models'


def test_test_provider_requires_api_key():
    result = Bridge().test_provider("https://example.com/v1", "")

    assert result == {"ok": False, "error": "Chave API não informada."}


def test_test_provider_reports_actionable_401_without_exposing_key(monkeypatch):
    response = Mock()
    response.status_code = 401
    response.json.return_value = {
        "error": {"message": "invalid key bad-key"}
    }
    monkeypatch.setattr("ai_bridge.bridge.httpx.get", lambda *args, **kwargs: response)

    result = Bridge().test_provider("https://example.com/v1", "bad-key", "DeepSeek")

    assert result["ok"] is False
    assert result["status_code"] == 401
    assert "HTTP 401" in result["error"]
    assert "autenticação recusada" in result["error"]
    assert "bad-key" not in result["error"]
    assert "[chave ocultada]" in result["error"]


def test_test_provider_reports_timeout(monkeypatch):
    def timeout(*args, **kwargs):
        request = httpx.Request("GET", "https://example.com/v1/models")
        raise httpx.TimeoutException("timeout", request=request)

    monkeypatch.setattr("ai_bridge.bridge.httpx.get", timeout)

    result = Bridge().test_provider("https://example.com/v1", "test-key")

    assert result == {"ok": False, "error": "Timeout ao conectar."}


def test_activate_target_switches_in_one_action_and_restarts_running_client(monkeypatch):
    from ai_bridge import bridge as bridge_module
    app = bridge_module.Bridge()
    monkeypatch.setattr(bridge_module, "_target_state", lambda _target: {
        "id": "claude_desktop", "installed": True, "connected": False, "mode": "original"
    })
    monkeypatch.setattr(bridge_module.launchers, "is_running", lambda _target: True)
    monkeypatch.setattr(app, "_preflight_active_provider", lambda: {"ok": True})
    monkeypatch.setattr(app, "connect_target", lambda target: {"ok": True, "port": 38771})
    calls = []
    monkeypatch.setattr(bridge_module.launchers, "launch_target", lambda target, restart=False: (calls.append((target, restart)) or {"launched": True, "restarted": True}))

    result = app.activate_target("claude_desktop", "bridge")

    assert result["ok"] is True
    assert result["mode"] == "bridge"
    assert calls == [("claude_desktop", True)]
    assert "confirm_restart" not in result


def test_activate_target_configures_and_restarts_in_one_action(monkeypatch):
    from ai_bridge import bridge as bridge_module
    app = bridge_module.Bridge()
    calls = []
    monkeypatch.setattr(bridge_module, "_target_state", lambda _target: {
        "id": "claude_desktop", "installed": True, "connected": False, "mode": "original"
    })
    monkeypatch.setattr(bridge_module.launchers, "is_running", lambda _target: True)
    monkeypatch.setattr(app, "_preflight_active_provider", lambda: {"ok": True})
    monkeypatch.setattr(app, "connect_target", lambda _target: {"ok": True, "port": 38771})
    monkeypatch.setattr(bridge_module.launchers, "launch_target", lambda target, restart=False: (
        calls.append((target, restart)) or {"launched": True, "restarted": True}
    ))

    result = app.activate_target("claude_desktop", "bridge")

    assert result["ok"] is True
    assert result["mode"] == "bridge"
    assert calls == [("claude_desktop", True)]


def test_activate_original_mode_restores_and_opens_codex(monkeypatch):
    from ai_bridge import bridge as bridge_module
    app = bridge_module.Bridge()
    calls = []
    monkeypatch.setattr(bridge_module, "_target_state", lambda _target: {
        "id": "codex", "installed": True, "connected": True, "port": 38771
    })
    monkeypatch.setattr(bridge_module.launchers, "is_running", lambda _target: False)
    monkeypatch.setattr(app, "disconnect_target", lambda _target: {"ok": True})
    monkeypatch.setattr(bridge_module.launchers, "launch_target", lambda target, restart=False: (
        calls.append((target, restart)) or {"launched": True, "restarted": False}
    ))

    result = app.activate_target("codex", "original")

    assert result["ok"] is True
    assert result["mode"] == "original"
    assert calls == [("codex", False)]


def test_activate_bridge_blocks_when_selected_provider_fails_preflight(monkeypatch):
    from ai_bridge import bridge as bridge_module
    app = bridge_module.Bridge()
    monkeypatch.setattr(bridge_module, "_target_state", lambda _target: {
        "id": "codex", "installed": True, "connected": False, "port": None
    })
    monkeypatch.setattr(app, "_preflight_active_provider", lambda: {
        "ok": False, "error": "O provedor DeepSeek não passou no teste: HTTP 401"
    })
    monkeypatch.setattr(app, "connect_target", lambda _target: (_ for _ in ()).throw(AssertionError("must not change config")))
    monkeypatch.setattr(bridge_module.launchers, "launch_target", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not launch")))

    result = app.activate_target("codex", "bridge")

    assert result["ok"] is False
    assert "HTTP 401" in result["error"]


def test_failed_restart_rolls_back_the_requested_mode(monkeypatch):
    from ai_bridge import bridge as bridge_module
    app = bridge_module.Bridge()
    calls = []
    monkeypatch.setattr(bridge_module, "_target_state", lambda _target: {
        "id": "codex", "installed": True, "connected": True, "port": 38771
    })
    monkeypatch.setattr(bridge_module.launchers, "is_running", lambda _target: True)
    monkeypatch.setattr(app, "disconnect_target", lambda target: calls.append(("disconnect", target)) or {"ok": True})
    monkeypatch.setattr(app, "connect_target", lambda target: calls.append(("connect", target)) or {"ok": True, "port": 38771})
    monkeypatch.setattr(bridge_module.launchers, "launch_target", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("app did not restart")))

    result = app.activate_target("codex", "original")

    assert result["ok"] is False
    assert "configuração anterior foi restaurada" in result["error"]
    assert calls == [("disconnect", "codex"), ("connect", "codex")]


def test_clicking_original_mode_again_restarts_stale_claude_window(monkeypatch):
    from ai_bridge import bridge as bridge_module
    app = bridge_module.Bridge()
    calls = []
    monkeypatch.setattr(bridge_module, "_target_state", lambda _target: {
        "id": "claude_desktop", "installed": True, "connected": False, "mode": "original"
    })
    monkeypatch.setattr(bridge_module.launchers, "is_running", lambda _target: True)
    monkeypatch.setattr(bridge_module.launchers, "launch_target", lambda target, restart=False: (
        calls.append((target, restart)) or {"launched": True, "restarted": True}
    ))

    result = app.activate_target("claude_desktop", "original")

    assert result["ok"] is True
    assert calls == [("claude_desktop", True)]


def test_reconcile_proxy_clients_updates_stale_managed_port(monkeypatch):
    from ai_bridge import bridge as bridge_module

    app = bridge_module.Bridge()
    updates = []
    monkeypatch.setattr(bridge_module.proxy, "get_port", lambda: 58563)
    monkeypatch.setattr(bridge_module.claude_code, "state", lambda: Mock(connected=False))
    monkeypatch.setattr(bridge_module.claude_desktop, "state", lambda: Mock(mode="bridge"))
    monkeypatch.setattr(bridge_module.codex_mod, "state", lambda: Mock(connected=False))
    monkeypatch.setattr(bridge_module.launchers, "is_running", lambda target: False)
    monkeypatch.setattr(bridge_module, "_target_state", lambda target: {
        "port": 38771 if target == "claude_desktop" else None,
    })
    monkeypatch.setattr(bridge_module.claude_desktop, "connect", lambda port: updates.append(port))

    result = app.reconcile_proxy_clients()

    assert result == {"ok": True, "port": 58563, "updated": ["claude_desktop"], "errors": []}
    assert updates == [58563]
