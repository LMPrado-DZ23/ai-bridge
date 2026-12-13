import os
from pathlib import Path

from scripts import isolated_smoke


def test_smoke_defaults_are_scoped_and_preserve_explicit_values(monkeypatch, tmp_path):
    root = tmp_path / 'smoke'
    monkeypatch.setenv('AI_BRIDGE_SMOKE_ROOT', str(root))
    for name in (
        'AI_BRIDGE_TOKENS_FILE', 'AI_BRIDGE_JOBS_DB', 'AI_BRIDGE_RESULTS_DB',
        'AI_BRIDGE_RESULTS_KEY', 'AI_BRIDGE_VERSION_CACHE', 'AI_BRIDGE_EVENTLOG_DIR',
        'AI_BRIDGE_HANDOFF_DIR', 'AI_BRIDGE_POLICY_FILE',
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('AI_BRIDGE_CONFIG', str(tmp_path / 'explicit.json'))

    result = isolated_smoke.prepare()

    assert result == root.resolve()
    assert Path(os.environ['AI_BRIDGE_CONFIG']) == tmp_path / 'explicit.json'
    assert Path(os.environ['AI_BRIDGE_TOKENS_FILE']) == root / 'proxy-tokens.json'
    assert Path(os.environ['AI_BRIDGE_HANDOFF_DIR']) == root / 'handoffs'
