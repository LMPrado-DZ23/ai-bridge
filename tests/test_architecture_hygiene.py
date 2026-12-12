from __future__ import annotations

from pathlib import Path

from scripts.architecture_check import check


ROOT = Path(__file__).resolve().parents[1]


def test_architecture_graph_has_no_internal_cycles_or_tracked_junk():
    result = check(ROOT)
    assert result["cycles"] == []
    assert result["tracked_generated"] == []


def test_build_only_dependencies_are_not_runtime_dependencies():
    result = check(ROOT)
    assert result["runtime_contains_pyinstaller"] is False
    assert result["build_contains_pyinstaller"] is True
    assert result["unused_declared_runtime"] == []
    assert result["core_ui_imports"] == []
