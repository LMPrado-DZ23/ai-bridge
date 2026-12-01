import pytest
from ai_bridge.agents import delegate, discover

def test_consent_required():
    with pytest.raises(PermissionError):
        delegate("codex", "review", ".")

@pytest.mark.parametrize("agent,prompt", [("unknown","hello"),("codex",""),("codex","--help")])
def test_invalid_request(agent,prompt):
    with pytest.raises(ValueError):
        delegate(agent,prompt,".",consent=True)

def test_discovery():
    # Desde o R4 (2026-12-01) qwen e kimi também lançam: o `--help` deles
    # documenta `-p/--prompt` não-interativo, e o adaptador exige lançamento.
    assert set(discover()) == {"codex", "claude", "cursor", "copilot", "gemini", "aider", "vibe",
                               "opencode", "qwen", "kimi"}
