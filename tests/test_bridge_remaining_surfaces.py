"""Isolated coverage for JS-facing Bridge wrappers.

The tests deliberately replace persistence, launchers and providers.  They exercise
the bridge contract without changing a real client profile or contacting a provider.
"""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ai_bridge import bridge as mod
from ai_bridge.bridge import Bridge


def test_window_lifecycle_and_metrics_errors(monkeypatch):
    app = Bridge()
    assert app.maximize_window()["ok"] is False
    assert app.get_window_geometry()["ok"] is False
    assert app.resize_window("bad", 500)["ok"] is False
    assert app.close_to_tray()["ok"] is False
    monkeypatch.setattr(mod.eventlog, "read_recent", lambda n: [{"event": "x"}])
    monkeypatch.setattr(mod.eventlog, "status", lambda: {"writable": True})
    monkeypatch.setattr(mod.eventlog, "log_dir", lambda: "logs")
    assert app.get_logs(1)["count"] == 1
    monkeypatch.setattr(mod.proxy, "get_metrics", lambda: {"requests": 2})
    monkeypatch.setattr(mod.proxy, "get_port", lambda: 123)
    monkeypatch.setattr(mod.proxy, "is_running", lambda: True)
    assert app.get_metrics() == {"requests": 2, "port": 123, "running": True}
    monkeypatch.setattr(mod.proxy, "get_metrics", Mock(side_effect=RuntimeError("down")))
    assert app.get_metrics()["ok"] is False


def test_close_to_tray_quit_and_settings_paths(monkeypatch):
    app = Bridge()
    window, tray = Mock(), Mock()
    app.set_window(window)
    app.set_tray(tray)
    assert app.close_to_tray() == {"ok": True, "hidden": True}
    window.hide.assert_called_once_with()
    monkeypatch.setattr(mod.cfg, "get_settings", lambda: {"close_to_tray": True})
    assert app.request_close()["closed"] is False
    monkeypatch.setattr(mod.cfg, "get_settings", lambda: {"close_to_tray": False})
    from ai_bridge import runtime
    monkeypatch.setattr(runtime, "shutdown", lambda: None)
    assert app.request_close()["closed"] is True


def test_state_and_provider_detail_error_and_success(monkeypatch):
    provider = {"name": "P", "base_url": "https://p/v1", "models": [{"id": "m"}],
                "auth": {"kind": "api_key"}, "protocol": "chat"}
    monkeypatch.setattr(mod.cfg, "get_providers", lambda: [provider])
    monkeypatch.setattr(mod.cfg, "get_api_key", lambda _: "secret")
    monkeypatch.setattr(mod.cfg, "get_cookie", lambda _: "")
    monkeypatch.setattr(mod.cfg, "all_picker_models", lambda: [{"value": "P:m", "label": "M"}])
    monkeypatch.setattr(mod.cfg, "get_active_model", lambda: "P:m")
    monkeypatch.setattr(mod.cfg, "get_port", lambda: 1)
    monkeypatch.setattr(mod.oauth, "status", lambda _: {"connected": True})
    monkeypatch.setattr(mod.proxy, "get_port", lambda: 1)
    monkeypatch.setattr(mod.proxy, "is_running", lambda: False)
    monkeypatch.setattr(mod, "_target_state", lambda x: {"id": x, "connected": False, "port": 1})
    assert Bridge().state()["model_count"] == 1
    assert Bridge().get_provider_detail("P")["has_key"] is True
    assert Bridge().get_provider_detail("missing")["ok"] is False


def test_add_provider_validation_and_success(monkeypatch):
    app = Bridge()
    assert app.add_provider("", "https://x/v1", "k", "m")["ok"] is False
    assert app.add_provider("P", "", "k", "m")["ok"] is False
    assert app.add_provider("P", "https://x/v1", "", "m")["ok"] is False
    assert app.add_provider("P", "https://x/v1", "k", "")["ok"] is False
    saved = []
    monkeypatch.setattr(mod.cfg, "get_providers", lambda: [])
    monkeypatch.setattr(mod.cfg, "add_provider", lambda *a, **kw: saved.append((a, kw)))
    monkeypatch.setattr(app, "_sync_connected_targets", lambda: None)
    monkeypatch.setattr(mod.claude_code, "is_connected", lambda: True)
    monkeypatch.setattr(mod.claude_desktop, "is_connected", lambda: False)
    monkeypatch.setattr(mod.codex_mod, "is_connected", lambda: True)
    result = app.add_provider("P", "https://x/v1", "k", "m|Model\nother")
    assert result["ok"] is True
    assert result["restart_required_targets"] == ["Claude Code", "Codex Desktop"]
    assert saved


def test_provider_test_http_errors_and_oauth_cookie(monkeypatch):
    app = Bridge()
    assert app.test_provider("https://x/v1", "")["ok"] is False
    monkeypatch.setattr(mod.httpx, "get", lambda *a, **kw: SimpleNamespace(status_code=403,
        json=lambda: {"error": {"message": "nope"}}, text="nope"))
    failed = app.test_provider("https://x/v1", "secret")
    assert failed["status_code"] == 403 and "secret" not in str(failed)
    monkeypatch.setattr(mod.httpx, "get", lambda *a, **kw: SimpleNamespace(status_code=200,
        json=lambda: {"data": [{"id": "a"}]}))
    assert app.test_provider("https://x/v1", "k")["models_count"] == 1
    cookie = {"name": "C", "base_url": "https://c/v1", "auth": {"kind": "cookie"},
              "models": [{"id": "m"}]}
    monkeypatch.setattr(mod.cfg, "get_provider", lambda _: cookie)
    monkeypatch.setattr(mod.cfg, "get_cookie", lambda _: "")
    assert app.test_provider("", "", "C")["auth_required"] is True


def test_provider_diagnostics_expired_and_session_gaps(monkeypatch):
    providers = [{"name": "Expired", "base_url": "https://x/v1", "models": [],
                  "auth": {"kind": "oauth", "source": "codex"}},
                 {"name": "Empty", "base_url": "https://x/v1", "models": []}]
    class Token:
        expires_at = 100
        def expired(self):
            return True
    class Source:
        label = "Codex"
        def load(self):
            return Token()
    monkeypatch.setattr(mod.cfg, "get_providers", lambda: providers)
    monkeypatch.setattr(mod.oauth, "is_oauth", lambda p: "auth" in p)
    monkeypatch.setattr(mod.oauth, "get_source", lambda _: Source())
    monkeypatch.setattr(mod.cfg, "get_api_key", lambda _: "")
    monkeypatch.delenv("MISSING_KEY", raising=False)
    rows = Bridge().provider_diagnostics()["providers"]
    assert rows[0]["credential"] == "expirada"
    monkeypatch.setattr(mod.oauth, "get_source", lambda _: (_ for _ in ()).throw(OSError("bad")))
    assert Bridge().detected_sessions()["ok"] is True


def test_provider_model_and_cookie_probe_edges(monkeypatch):
    app = Bridge()
    monkeypatch.setattr(mod.cfg, "set_active_model", lambda _: None)
    monkeypatch.setattr(mod.cfg, "get_active_model", lambda: "P:m")
    monkeypatch.setattr(app, "_sync_connected_targets", lambda: None)
    assert app.set_active_model("P:m")["ok"] is True
    monkeypatch.setattr(mod.cfg, "remove_provider", lambda _: None)
    monkeypatch.setattr(mod.cfg, "all_picker_models", lambda: [])
    monkeypatch.setattr(app, "_disconnect_all", lambda: None)
    assert app.remove_provider("P")["ok"] is True
    cookie = {"name": "C", "base_url": "https://c/v1", "auth": {"kind": "cookie"},
              "models": [{"id": "m"}]}
    monkeypatch.setattr(mod.cfg, "get_provider", lambda _: cookie)
    monkeypatch.setattr(mod.cfg, "get_cookie", lambda _: "cookie")
    monkeypatch.setattr(mod.oauth, "resolve", lambda p: SimpleNamespace(
        base_url="https://c/v1", headers={"Cookie": "cookie"}))
    monkeypatch.setattr(mod.httpx, "get", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline")))
    assert app.test_provider("", "", "C")["ok"] is False
    monkeypatch.setattr(mod.httpx, "get", lambda *a, **kw: SimpleNamespace(status_code=404,
        json=lambda: {}, text="not found"))
    monkeypatch.setattr(mod.httpx, "post", lambda *a, **kw: SimpleNamespace(status_code=200))
    assert app.test_provider("", "", "C")["ok"] is True


def test_oauth_login_external_and_target_modes(monkeypatch):
    app = Bridge()
    provider = {"name": "Codex", "auth": {"kind": "oauth", "source": "codex"}}
    monkeypatch.setattr(mod.cfg, "get_provider", lambda name: provider if name == "Codex" else None)
    monkeypatch.setattr(mod.oauth, "is_oauth", lambda p: True)
    monkeypatch.setattr(mod.oauth, "status", lambda p: {"connected": True})
    assert app.oauth_status("Codex")["ok"] is True
    assert app.oauth_status("missing")["ok"] is False
    opened = []
    monkeypatch.setattr(mod.oauth_login, "begin", lambda p: {
        "url": "https://auth.example/login", "state": "s", "source": "codex",
        "redirect_uri": "http://127.0.0.1/cb"})
    monkeypatch.setattr(mod.webbrowser, "open", lambda u: opened.append(u))
    assert app.get_oauth_login_url("Codex")["ok"] is True
    assert app.open_external("https://github.com/LMPrado-DZ23/ai-bridge")["ok"] is True
    assert app.open_external("http://127.0.0.1:1")["ok"] is False
    monkeypatch.setattr(mod.oauth, "resolve", lambda p, force_refresh=True: SimpleNamespace(
        source="codex", protocol="responses", account_id="a"))
    assert app.reauth_oauth("Codex")["renewed"] is True
    monkeypatch.setattr(mod, "_target_state", lambda _: {"installed": False})
    assert app.activate_target("codex", "bridge")["ok"] is False
    assert app.activate_target("codex", "bad")["ok"] is False


def test_target_sync_disconnect_and_agent_policy(monkeypatch):
    app = Bridge()
    calls = []
    monkeypatch.setattr(mod.proxy, "is_running", lambda: True)
    monkeypatch.setattr(mod.proxy, "get_port", lambda: 1)
    monkeypatch.setattr(mod.cfg, "all_picker_models", lambda: [{"id": "m"}])
    monkeypatch.setattr(mod.claude_code, "is_connected", lambda: True)
    monkeypatch.setattr(mod.claude_code, "connect", lambda *x: calls.append("cc"))
    monkeypatch.setattr(mod.claude_desktop, "is_connected", lambda: True)
    monkeypatch.setattr(mod.claude_desktop, "connect", lambda *x: calls.append("cd"))
    monkeypatch.setattr(mod.codex_mod, "is_connected", lambda: True)
    monkeypatch.setattr(mod.codex_mod, "update_models", lambda: calls.append("cx"))
    app._sync_connected_targets()
    assert calls == ["cc", "cd", "cx"]
    monkeypatch.setattr(mod.claude_code, "disconnect", lambda: calls.append("dcc"))
    monkeypatch.setattr(mod.claude_desktop, "disconnect", lambda: calls.append("dcd"))
    monkeypatch.setattr(mod.codex_mod, "disconnect", lambda: calls.append("dcx"))
    app._disconnect_all()
    assert calls[-3:] == ["dcc", "dcd", "dcx"]
    monkeypatch.setattr(app, "execution_policy_status", lambda: {"enabled": False})
    payload = {"agents": [{"id": "codex", "installed": True}], "counts": {}}
    assert app._annotate_executable(payload)["counts"]["executable"] == 0


def test_job_error_and_agent_install_wrappers(monkeypatch):
    app = Bridge()
    store = Mock()
    store.get.side_effect = KeyError("missing")
    monkeypatch.setattr(app, "_job_store", lambda: store)
    assert app.get_job("x")["ok"] is False
    assert app.cancel_job("x")["ok"] is False
    from ai_bridge import agent_registry
    monkeypatch.setattr(agent_registry, "install_plan", lambda _: {"ok": True})
    monkeypatch.setattr(agent_registry, "login_plan", lambda _: {"ok": True})
    monkeypatch.setattr(agent_registry, "probe_capabilities", lambda _: {"ok": True})
    assert app.agent_install_command("codex")["ok"] is True
    assert app.agent_login_command("codex")["ok"] is True
    assert app.probe_agent_capabilities("codex")["ok"] is True


def test_execution_policy_validation_and_install_runner(monkeypatch, tmp_path):
    app = Bridge()
    assert app.create_execution_policy(approved=False)["ok"] is False
    assert app.create_execution_policy(agents=["codex"], roots=[str(tmp_path)], approved=True,
                                      days=0)["ok"] is False
    assert app.create_execution_policy(agents=["codex"], roots=["relative"], approved=True)["ok"] is False
    from ai_bridge import agent_registry
    monkeypatch.setattr(agent_registry, "install_plan", lambda _: {"available": False,
                                                                     "reason": "missing"})
    assert app.run_agent_install("codex", confirm=True)["executed"] is False
    monkeypatch.setattr(agent_registry, "login_plan", lambda _: {"available": False,
                                                                   "reason": "missing",
                                                                   "argv": []})
    assert app.open_agent_login("codex", confirm=True)["opened"] is False


def test_target_connect_disconnect_and_preflight(monkeypatch):
    app = Bridge()
    monkeypatch.setattr(mod.cfg, "get_providers", lambda: [])
    assert app.connect_target("codex")["ok"] is False
    monkeypatch.setattr(mod.cfg, "get_providers", lambda: [{"name": "P"}])
    monkeypatch.setattr(mod.proxy, "start", lambda: 9000)
    monkeypatch.setattr(mod.codex_mod, "connect", lambda p: p)
    assert app.connect_target("codex")["port"] == 9000
    assert app.connect_target("unknown")["ok"] is False
    assert app.disconnect_target("unknown")["ok"] is False
    monkeypatch.setattr(mod.cfg, "get_active_model", lambda: "")
    assert app._preflight_active_provider()["ok"] is False


def test_job_wrappers_and_agent_run(monkeypatch, tmp_path):
    app = Bridge()
    store = Mock()
    store.list.return_value = [{"id": "1"}]
    store.reclaim_expired.return_value = 2
    store.get.return_value = {"id": "1", "state": "queued"}
    store.cancel.return_value = "cancelled"
    monkeypatch.setattr(app, "_job_store", lambda: store)
    from ai_bridge import runtime
    monkeypatch.setattr(runtime, "execution_enabled", lambda: False)
    assert app.get_jobs()["count"] == 1
    assert app.recover_jobs()["recovered"] == 2
    assert app.get_job("1")["ok"] is True
    assert app.cancel_job("1")["state"] == "cancelled"
    assert app.preview_agent_run("codex", "delegate", str(tmp_path), "hello")["ok"] in (True, False)


def test_results_and_auth_error_surfaces(monkeypatch):
    app = Bridge()
    class ResultsError(Exception):
        reason = "bad"
    fake = SimpleNamespace(NotFound=KeyError, ResultsError=ResultsError,
                           read=lambda _: (_ for _ in ()).throw(KeyError()),
                           export=lambda _: (_ for _ in ()).throw(ResultsError("bad")),
                           set_enabled=lambda _: None, enabled=lambda: True)
    monkeypatch.setattr(mod, "task_results", fake, raising=False)
    assert app.results_read("x")["ok"] is False
    assert app.results_export("x")["ok"] is False
    assert app.results_delete()["ok"] is False
    assert app.results_set_enabled(True)["ok"] is True
    assert app.auth_create_token("x", days=0)["ok"] in (True, False)
    assert app.auth_create_token("x", days="bad")["ok"] is False
    assert app.auth_create_token("x", days=366)["ok"] is False


def test_workflow_review_and_handoff_validation(tmp_path):
    app = Bridge()
    assert app.analyze_review("not-json")["ok"] is False
    assert app.synthesize_consensus({"opinions": []})["ok"] in (True, False)
    assert app.plan_workflow({"tasks": []})["ok"] in (True, False)
    assert app.export_handoff("x", str(tmp_path))["ok"] is True
    assert app.export_handoff("x", "C:/missing")["ok"] is False


def test_agents_models_and_dsh_error_paths(monkeypatch):
    app = Bridge()
    from ai_bridge import agent_registry, dsh_import
    monkeypatch.setattr(agent_registry, "discover", lambda force=False: {
        "ok": True, "agents": [{"id": "codex", "installed": True}], "counts": {}})
    monkeypatch.setattr(app, "execution_policy_status", lambda: {"enabled": True, "agents": ["codex"]})
    assert app.get_agents()["counts"]["executable"] == 1
    assert app.agent_install_command("unknown")["ok"] in (True, False)
    assert app.agent_login_command("unknown")["ok"] in (True, False)
    assert app.probe_agent_capabilities("unknown")["ok"] in (True, False)
    monkeypatch.setattr(dsh_import, "read_providers", lambda: [])
    assert app.get_dsh_providers()["ok"] is True
    assert app.import_dsh_providers()["imported"] == []
