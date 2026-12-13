"""Contrato e segurança do Adapter SDK (F2).

O resolvedor lê shims `.cmd`/`.ps1` como texto e devolve um plano `argv`.
Ele nunca executa o shim, nunca monta string de comando e recusa destinos
ambíguos, inexistentes ou fora do diretório do shim.
"""
import os
from pathlib import Path

import pytest

from ai_bridge.adapters import contract, resolve_launch
from ai_bridge.adapters.wrappers import is_shim, resolve_launch as resolve_direct


CMD_SHIM = r'''@ECHO off
GOTO start
:find_dp0
SET dp0=%~dp0
EXIT /b
:start
SETLOCAL
CALL :find_dp0

IF EXIST "%dp0%\node.exe" (
  SET "_prog=%dp0%\node.exe"
) ELSE (
  SET "_prog=node"
  SET PATHEXT=%PATHEXT:;.JS;=;%
)

endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\node_modules\demo\bin\demo.js" %*
'''

PS1_SHIM = '''#!/usr/bin/env pwsh
$basedir=Split-Path $MyInvocation.MyCommand.Definition -Parent
& node "$basedir/node_modules/demo/bin/demo.js" $args
'''


def _which(mapping):
    return lambda name: mapping.get(name)


def _make_shim(tmp_path: Path, name: str, content: str, *, with_script: bool = True) -> Path:
    shim = tmp_path / name
    shim.write_text(content, encoding='utf-8')
    if with_script:
        script = tmp_path / 'node_modules' / 'demo' / 'bin' / 'demo.js'
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text('console.log("demo 1.0.0")', encoding='utf-8')
    return shim


def test_native_executable_is_a_native_plan(tmp_path):
    exe = tmp_path / 'codex.exe'
    exe.write_text('x', encoding='utf-8')
    resolution = resolve_launch(exe)
    assert resolution.launchable is True
    assert resolution.state == contract.VIA_NATIVE
    assert resolution.plan.via == contract.VIA_NATIVE
    assert resolution.plan.argv_for(('--version',)) == (str(exe), '--version')


def test_cmd_shim_resolves_to_node_script_without_touching_the_shell(tmp_path):
    shim = _make_shim(tmp_path, 'demo.cmd', CMD_SHIM)
    resolution = resolve_launch(shim, which=_which({'node': r'C:\nodejs\node.exe'}))
    assert resolution.launchable is True
    assert resolution.state == contract.VIA_NODE
    plan = resolution.plan
    assert plan.executable == r'C:\nodejs\node.exe'
    assert plan.argv_for(('--version',)) == (
        r'C:\nodejs\node.exe', plan.script, '--version')
    assert plan.script.endswith('demo.js')
    assert os.path.isfile(plan.script)


def test_ps1_shim_is_supported_by_the_same_parser(tmp_path):
    shim = _make_shim(tmp_path, 'demo.ps1', PS1_SHIM)
    resolution = resolve_launch(shim, which=_which({'node': '/usr/bin/node'}))
    assert resolution.launchable is True
    assert resolution.plan.script.endswith('demo.js')


def test_shim_without_a_javascript_target_is_rejected(tmp_path):
    shim = _make_shim(tmp_path, 'demo.cmd', '@echo off\r\necho nothing\r\n', with_script=False)
    resolution = resolve_launch(shim, which=_which({'node': '/usr/bin/node'}))
    assert resolution.plan is None
    assert 'shim' in resolution.reason


def test_ambiguous_shim_is_rejected_instead_of_guessed(tmp_path):
    content = (r'"%dp0%\node_modules\a\bin\a.js" && node "%dp0%\node_modules\b\bin\b.js"')
    shim = _make_shim(tmp_path, 'demo.cmd', content)
    (tmp_path / 'node_modules' / 'a' / 'bin').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'node_modules' / 'a' / 'bin' / 'a.js').write_text('x', encoding='utf-8')
    (tmp_path / 'node_modules' / 'b' / 'bin').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'node_modules' / 'b' / 'bin' / 'b.js').write_text('x', encoding='utf-8')
    resolution = resolve_launch(shim, which=_which({'node': '/usr/bin/node'}))
    assert resolution.plan is None
    assert 'ambíguo' in resolution.reason


def test_script_outside_the_shim_directory_is_rejected(tmp_path):
    outside = tmp_path.parent / 'outside.js'
    outside.write_text('x', encoding='utf-8')
    shim_dir = tmp_path / 'npm'
    shim_dir.mkdir()
    shim = shim_dir / 'demo.cmd'
    shim.write_text('@echo off\r\nnode "..\\..\\outside.js"\r\n', encoding='utf-8')
    resolution = resolve_launch(shim, which=_which({'node': '/usr/bin/node'}))
    assert resolution.plan is None
    assert 'fora do diretório' in resolution.reason


def test_missing_node_is_reported(tmp_path):
    shim = _make_shim(tmp_path, 'demo.cmd', CMD_SHIM)
    resolution = resolve_launch(shim, which=_which({}))
    assert resolution.plan is None
    assert 'Node.js' in resolution.reason


def test_oversized_shim_is_refused(tmp_path):
    shim = tmp_path / 'demo.cmd'
    shim.write_text('x' * 70_000, encoding='utf-8')
    resolution = resolve_launch(shim, which=_which({'node': '/usr/bin/node'}))
    assert resolution.plan is None
    assert 'grande demais' in resolution.reason


def test_missing_file_is_rejected(tmp_path):
    resolution = resolve_launch(tmp_path / 'nope.cmd')
    assert resolution.plan is None
    assert 'não encontrado' in resolution.reason


@pytest.mark.parametrize('name', ['demo.cmd', 'demo.BAT', 'demo.ps1', 'demo.PS1'])
def test_is_shim_detects_windows_launchers(name):
    assert is_shim(name) is True


@pytest.mark.parametrize('name', ['demo.exe', 'demo.js', 'demo', 'demo.sh'])
def test_is_shim_ignores_native_and_foreign_launchers(name):
    assert is_shim(name) is False


def test_contract_capabilities_default_to_unverified():
    caps = contract.capabilities()
    assert caps['discover'] is True
    assert caps['delegate'] == 'unverified'
    assert caps['review'] == 'unverified'
    with pytest.raises(ValueError):
        contract.capabilities(teleport='yes')


def test_contract_never_exposes_a_shell_launcher():
    """`via` só admite nativo ou node; shell não é uma opção do contrato."""
    assert {contract.VIA_NATIVE, contract.VIA_NODE} == {'native', 'node-shim'}
    for module in (contract.__file__, resolve_direct.__module__ and
                   __import__('ai_bridge.adapters.wrappers', fromlist=['x']).__file__):
        source = Path(module).read_text(encoding='utf-8')
        assert 'shell=True' not in source


def test_shim_pointing_at_a_native_exe_is_supported(tmp_path):
    """`claude.cmd` do npm aponta para um .exe nativo, não para JavaScript."""
    exe = tmp_path / "node_modules" / "demo" / "bin" / "demo.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x", encoding="utf-8")
    shim = tmp_path / "demo.cmd"
    shim.write_text(
        '@echo off\r\n"%dp0%\\node_modules\\demo\\bin\\demo.exe"   %*\r\n',
        encoding="utf-8")
    resolution = resolve_launch(shim, which=_which({"node": "/usr/bin/node"}))
    assert resolution.launchable is True
    assert resolution.state == contract.VIA_NATIVE
    assert resolution.plan.executable.endswith("demo.exe")


def test_node_exe_inside_the_shim_is_not_mistaken_for_the_cli(tmp_path):
    """O shim do npm cita %dp0%\\node.exe; ele nunca pode ser o alvo."""
    (tmp_path / "node.exe").write_text("x", encoding="utf-8")
    shim = _make_shim(tmp_path, "demo.cmd", CMD_SHIM)
    resolution = resolve_launch(shim, which=_which({"node": r"C:\nodejs\node.exe"}))
    assert resolution.launchable is True
    assert resolution.state == contract.VIA_NODE          # script JS tem prioridade
    assert not resolution.plan.executable.endswith(str(tmp_path / "node.exe"))


def test_warning_before_the_version_line_is_skipped(tmp_path):
    from ai_bridge import agent_registry
    import sys
    result = agent_registry._probe_version(
        sys.executable,
        ("-c", "import sys; print('WARNING: stale arg0'); print('tool 2.3.4')"))
    assert result["status"] == "ok"
    assert result["version"] == "tool 2.3.4"


def test_cursor_versioned_launcher_resolves_without_shell(tmp_path):
    """Cursor's cmd->ps1 wrapper can be resolved to its bundled node/index pair."""
    root = tmp_path / 'cursor-agent'
    version = root / 'versions' / '2026.11.22-e9042b2'
    version.mkdir(parents=True)
    (root / 'cursor-agent.cmd').write_text(
        '@echo off\npowershell -File "%~dp0cursor-agent.ps1" %*\n',
        encoding='utf-8')
    (root / 'cursor-agent.ps1').write_text(
        '$scriptPath = Split-Path -parent $MyInvocation.MyCommand.Definition\n'
        '$versionDir = Get-ChildItem -Path "$scriptPath\\versions"\n'
        '& "$scriptPath\\versions\\$versionDir\\node.exe" '
        '"$scriptPath\\versions\\$versionDir\\index.js" $args\n',
        encoding='utf-8')
    (version / 'node.exe').write_text('node', encoding='utf-8')
    (version / 'index.js').write_text('console.log("cursor 1.0.0")', encoding='utf-8')
    resolution = resolve_direct(root / 'cursor-agent.cmd', which=_which({'node': '/usr/bin/node'}))
    assert resolution.launchable is True
    assert resolution.state == contract.VIA_NODE
    assert resolution.plan.script.endswith('index.js')
    assert resolution.plan.executable.endswith('node.exe')
