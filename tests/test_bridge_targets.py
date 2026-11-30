"""Destinos: instalado vem da descoberta real, nao de constante."""


def test_claude_code_installed_flag_comes_from_discovery(monkeypatch):
    from ai_bridge import bridge

    monkeypatch.setattr(bridge, '_agent_installed', lambda agent_id: False)
    assert bridge._target_state('claude_code')['installed'] is False

    monkeypatch.setattr(bridge, '_agent_installed', lambda agent_id: True)
    assert bridge._target_state('claude_code')['installed'] is True
