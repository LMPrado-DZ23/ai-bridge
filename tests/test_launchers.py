"""Regression tests for launching the actual desktop clients, not their CLIs."""
import subprocess
import sys
from unittest.mock import Mock

import pytest

from ai_bridge import launchers


def test_run_hidden_suppresses_windows_console(monkeypatch):
    class StartupInfo:
        def __init__(self):
            self.dwFlags = 0
            self.wShowWindow = -1

    run = Mock(return_value=Mock(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(launchers.sys, "platform", "win32")
    monkeypatch.setattr(launchers.subprocess, "run", run)
    monkeypatch.setattr(launchers.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(launchers.subprocess, "STARTF_USESHOWWINDOW", 1, raising=False)
    monkeypatch.setattr(launchers.subprocess, "STARTUPINFO", StartupInfo, raising=False)

    launchers._run_hidden(["powershell.exe", "-Command", "exit 0"], capture_output=True)

    kwargs = run.call_args.kwargs
    assert kwargs["creationflags"] == 0x08000000
    assert kwargs["startupinfo"].dwFlags & 1
    assert kwargs["startupinfo"].wShowWindow == 0


def test_launch_codex_uses_installed_desktop_app(monkeypatch):
    popen = Mock()
    monkeypatch.setattr(launchers.sys, "platform", "win32")
    monkeypatch.setattr(launchers.subprocess, "Popen", popen)
    monkeypatch.setattr(launchers, "_wait_for_desktop_main_process", Mock())

    launchers.launch_target("codex")

    args = popen.call_args.args[0]
    assert args[0] == "explorer.exe"
    assert args[1] == r"shell:AppsFolder\OpenAI.Codex_2p2nqsd0c76g0!App"
    kwargs = popen.call_args.kwargs
    assert kwargs["close_fds"] is True
    if getattr(launchers.subprocess, "CREATE_NO_WINDOW", 0):
        assert kwargs["creationflags"] == launchers.subprocess.CREATE_NO_WINDOW
    if "startupinfo" in kwargs:
        assert kwargs["startupinfo"].wShowWindow == 0


def test_launch_claude_desktop_uses_installed_msix_app(monkeypatch):
    popen = Mock()
    monkeypatch.setattr(launchers.sys, "platform", "win32")
    monkeypatch.setattr(launchers.subprocess, "Popen", popen)
    monkeypatch.setattr(launchers.Path, "is_file", lambda self: False)
    monkeypatch.setattr(launchers.Path, "glob", lambda self, pattern: [])
    monkeypatch.setattr(launchers, "_wait_for_desktop_main_process", Mock())

    launchers.launch_target("claude_desktop")

    args = popen.call_args.args[0]
    assert args[0] == "explorer.exe"
    assert args[1] == r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"


def test_launch_claude_desktop_prefers_anthropic_local_install(monkeypatch):
    popen = Mock()
    monkeypatch.setattr(launchers.sys, "platform", "win32")
    monkeypatch.setattr(launchers.subprocess, "Popen", popen)
    monkeypatch.setattr(launchers, "_wait_for_desktop_main_process", Mock())
    exe = launchers.Path(r"C:\Users\tester\AppData\Local\AnthropicClaude\app-1\claude.exe")
    monkeypatch.setattr(launchers.Path, "is_file", lambda self: False)
    monkeypatch.setattr(launchers.Path, "glob", lambda self, pattern: [exe])

    launchers.launch_target("claude_desktop")

    assert popen.call_args.args[0] == [str(exe)]


def test_launch_claude_desktop_prefers_stable_root_launcher(monkeypatch):
    popen = Mock()
    monkeypatch.setattr(launchers.sys, "platform", "win32")
    monkeypatch.setattr(launchers.subprocess, "Popen", popen)
    monkeypatch.setattr(launchers, "_wait_for_desktop_main_process", Mock())
    root = launchers.Path(launchers.os.environ.get("LOCALAPPDATA", "")) / "AnthropicClaude" / "claude.exe"
    monkeypatch.setattr(launchers.Path, "is_file", lambda self: self == root)
    monkeypatch.setattr(
        launchers.Path,
        "glob",
        lambda self, pattern: [launchers.Path(r"C:\Users\tester\AppData\Local\AnthropicClaude\app-99\claude.exe")],
    )

    launchers.launch_target("claude_desktop")

    assert popen.call_args.args[0] == [str(root)]


def test_codex_target_no_longer_launches_cli(monkeypatch):
    desktop = Mock()
    cli = Mock()
    monkeypatch.setattr(launchers, "_launch_codex_desktop", desktop)
    monkeypatch.setattr(launchers, "_launch_cli", cli)
    monkeypatch.setattr(launchers, "_wait_for_desktop_main_process", Mock())

    result = launchers.launch_target("codex")

    assert result["launched"] is True
    desktop.assert_called_once_with()
    cli.assert_not_called()


def test_restart_claude_desktop_waits_for_main_process_before_relaunch(monkeypatch):
    run = Mock(return_value=Mock(returncode=0, stdout="", stderr=""))
    launch = Mock()
    wait = Mock()
    monkeypatch.setattr(launchers, "_claude_desktop_processes", lambda: [{"ProcessId": 10}])
    monkeypatch.setattr(launchers.subprocess, "run", run)
    monkeypatch.setattr(launchers, "_launch_claude_desktop", launch)
    monkeypatch.setattr(launchers, "_wait_for_desktop_main_process", wait)

    result = launchers._restart_claude_desktop()

    assert result == {"launched": True, "restarted": True}
    script = run.call_args.args[0][-1]
    assert "CloseMainWindow()" in script
    assert "CommandLine -notmatch '--type='" in script
    assert "AddSeconds(6)" in script
    assert "Stop-Process -Id $root.ProcessId -Force" in script
    launch.assert_called_once_with()
    wait.assert_called_once_with("claude_desktop")


def test_restart_codex_desktop_refuses_to_launch_if_graceful_close_fails(monkeypatch):
    run = Mock(return_value=Mock(returncode=23, stdout="", stderr="still running"))
    launch = Mock()
    monkeypatch.setattr(launchers, "_codex_desktop_processes", lambda: [{"ProcessId": 10}])
    monkeypatch.setattr(launchers.subprocess, "run", run)
    monkeypatch.setattr(launchers, "_launch_codex_desktop", launch)

    import pytest
    with pytest.raises(RuntimeError, match="não fechou de forma segura"):
        launchers._restart_codex_desktop()
    launch.assert_not_called()

def test_restart_waits_for_actual_windows_main_process(monkeypatch):
    run = Mock(return_value=Mock(returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(launchers.sys, "platform", "win32")
    monkeypatch.setattr(launchers.subprocess, "run", run)

    launchers._wait_for_desktop_main_process("claude_desktop", timeout=4)

    script = run.call_args.args[0][-1]
    assert r"*\AnthropicClaude\app-*\claude.exe" in script
    assert r"*\WindowsApps\Claude_*\app\Claude.exe" in script
    assert "MainWindowHandle -ne 0" in script
    assert "MainWindowTitle" in script
    assert "AddSeconds(4)" in script


def test_claude_detection_accepts_anthropic_desktop_install_path(monkeypatch):
    run = Mock(return_value=Mock(returncode=0, stdout='[{"ProcessId": 10}]', stderr=""))
    monkeypatch.setattr(launchers.sys, "platform", "win32")
    monkeypatch.setattr(launchers.subprocess, "run", run)

    assert launchers._claude_desktop_processes() == [{"ProcessId": 10}]
    script = run.call_args.args[0][-1]
    assert r"*\AnthropicClaude\app-*\claude.exe" in script


@pytest.mark.parametrize('name', ['_claude_desktop_processes', '_codex_desktop_processes'])
def test_desktop_detection_handles_non_windows_and_probe_failures(monkeypatch, name):
    monkeypatch.setattr(launchers.sys, 'platform', 'linux')
    assert getattr(launchers, name)() == []

    monkeypatch.setattr(launchers.sys, 'platform', 'win32')
    monkeypatch.setattr(launchers.subprocess, 'run', Mock(return_value=Mock(returncode=1, stdout='')))
    assert getattr(launchers, name)() == []
    monkeypatch.setattr(launchers.subprocess, 'run', Mock(return_value=Mock(returncode=0, stdout='{}')))
    assert getattr(launchers, name)() == [{}]
    monkeypatch.setattr(launchers.subprocess, 'run', Mock(side_effect=ValueError('bad json')))
    assert getattr(launchers, name)() == []


def test_is_running_only_reports_supported_desktop_targets(monkeypatch):
    monkeypatch.setattr(launchers, '_claude_desktop_processes', lambda: [1])
    monkeypatch.setattr(launchers, '_codex_desktop_processes', lambda: [])
    assert launchers.is_running('claude_desktop') is True
    assert launchers.is_running('codex') is False
    assert launchers.is_running('claude_code') is False


def test_msix_launcher_rejects_non_windows(monkeypatch):
    monkeypatch.setattr(launchers.sys, 'platform', 'linux')
    with pytest.raises(RuntimeError, match='requer Windows'):
        launchers._launch_msix_app('Example.App')


def test_claude_launcher_supports_macos_and_rejects_other_platforms(monkeypatch):
    popen = Mock()
    monkeypatch.setattr(launchers.subprocess, 'Popen', popen)
    monkeypatch.setattr(launchers.sys, 'platform', 'darwin')
    launchers._launch_claude_desktop()
    popen.assert_called_once_with(['open', 'claude://claude.ai/new'])
    monkeypatch.setattr(launchers.sys, 'platform', 'linux')
    with pytest.raises(RuntimeError, match='não é suportada'):
        launchers._launch_claude_desktop()
    with pytest.raises(RuntimeError, match='não é suportada'):
        launchers._launch_codex_desktop()


def test_wait_for_desktop_is_noop_off_windows_and_rejects_bad_start(monkeypatch):
    monkeypatch.setattr(launchers.sys, 'platform', 'linux')
    launchers._wait_for_desktop_main_process('claude_desktop')
    monkeypatch.setattr(launchers.sys, 'platform', 'win32')
    monkeypatch.setattr(launchers.subprocess, 'run', Mock(return_value=Mock(returncode=24)))
    with pytest.raises(RuntimeError, match='não iniciou corretamente'):
        launchers._wait_for_desktop_main_process('claude_desktop', timeout=1)
    launchers._wait_for_desktop_main_process('unknown', timeout=1)


def test_restart_launches_missing_desktop_apps(monkeypatch):
    monkeypatch.setattr(launchers, '_claude_desktop_processes', lambda: [])
    monkeypatch.setattr(launchers, '_codex_desktop_processes', lambda: [])
    claude = Mock()
    codex = Mock()
    wait = Mock()
    monkeypatch.setattr(launchers, '_launch_claude_desktop', claude)
    monkeypatch.setattr(launchers, '_launch_codex_desktop', codex)
    monkeypatch.setattr(launchers, '_wait_for_desktop_main_process', wait)
    assert launchers._restart_claude_desktop() == {'launched': True, 'restarted': False}
    assert launchers._restart_codex_desktop() == {'launched': True, 'restarted': False}
    claude.assert_called_once_with()
    codex.assert_called_once_with()


def test_resolve_cli_finds_path_and_local_codex_candidate(monkeypatch, tmp_path):
    monkeypatch.setattr(launchers.shutil, 'which', lambda command: r'C:\bin' + '\\' + command + '.exe')
    assert launchers._resolve_cli('codex').endswith('codex.exe')
    monkeypatch.setattr(launchers.shutil, 'which', lambda command: None)
    monkeypatch.setattr(launchers.sys, 'platform', 'win32')
    candidate = tmp_path / 'codex.exe'
    candidate.write_text('fixture', encoding='utf-8')
    monkeypatch.setattr(launchers.os, 'environ', {'LOCALAPPDATA': str(tmp_path)})
    monkeypatch.setattr(launchers.Path, 'glob', lambda self, pattern: [candidate])
    assert launchers._resolve_cli('codex') == str(candidate)


def test_launch_target_rejects_unknown_client():
    with pytest.raises(RuntimeError, match='Aplicativo desconhecido'):
        launchers.launch_target('unknown')


# ─── linha de comando do terminal (revisão adversarial) ────

def _capture(monkeypatch, *, wt_path=None, exe=r'C:\Tools\codex.exe'):
    captured = []

    monkeypatch.setattr(launchers, '_resolve_cli', lambda command: exe)
    monkeypatch.setattr(launchers.shutil, 'which',
                        lambda name: wt_path if wt_path and 'wt' in name else None)
    monkeypatch.setattr(launchers.subprocess, 'Popen',
                        lambda argv, **kwargs: captured.append(
                            (argv if isinstance(argv, str) else list(argv), kwargs)))
    result = launchers._launch_cli('codex', 'Codex')
    return captured, result


@pytest.mark.skipif(sys.platform != 'win32', reason='cmd.exe só existe no Windows')
def test_cmd_receives_a_plain_path_when_no_quoting_is_needed(monkeypatch):
    """Sem `wt`, a linha é nossa: caminho simples vai sem aspas."""
    captured, result = _capture(monkeypatch)
    assert result == {'launched': True, 'restarted': False}
    command, _kwargs = captured[0]
    assert command == r'cmd.exe /k C:\Tools\codex.exe'
    assert '\\"' not in command


@pytest.mark.skipif(sys.platform != 'win32', reason='cmd.exe só existe no Windows')
def test_path_with_spaces_is_quoted_exactly_once(monkeypatch):
    exe = r'C:\Users\Joao Silva\AppData\Local\OpenAI\Codex\bin\x\codex.exe'
    captured, _ = _capture(monkeypatch, exe=exe)
    command, _kwargs = captured[0]
    assert command == f'cmd.exe /k "{exe}"'
    assert '\\"' not in command
    assert command.count('"') == 2


@pytest.mark.skipif(sys.platform != 'win32', reason='cmd.exe só existe no Windows')
def test_windows_terminal_gets_the_same_clean_argument(monkeypatch):
    captured, _ = _capture(monkeypatch, wt_path=r'C:\Windows\wt.exe',
                           exe=r'C:\Users\Ana Paula\codex.exe')
    argv, _kwargs = captured[0]
    assert argv[:5] == [r'C:\Windows\wt.exe', 'new-tab', '--title', 'Codex', 'cmd.exe']
    assert argv[5] == '/k'
    assert argv[6] == r'C:\Users\Ana Paula\codex.exe'
    assert '\\"' not in subprocess.list2cmdline(argv)


@pytest.mark.skipif(sys.platform != 'win32', reason='cmd.exe só existe no Windows')
def test_missing_cli_raises_instead_of_opening_a_broken_window(monkeypatch):
    monkeypatch.setattr(launchers, '_resolve_cli', lambda command: None)
    called = []
    monkeypatch.setattr(launchers.subprocess, 'Popen',
                        lambda argv, **kwargs: called.append(argv))
    with pytest.raises(RuntimeError, match='não foi encontrado'):
        launchers._launch_cli('codex', 'Codex')
    assert called == []


def test_non_windows_reports_unsupported_instead_of_guessing(monkeypatch):
    if sys.platform == 'win32':
        pytest.skip('comportamento específico de POSIX')
    monkeypatch.setattr(launchers, '_resolve_cli', lambda command: '/usr/bin/codex')
    with pytest.raises(RuntimeError, match='não está configurada'):
        launchers._launch_cli('codex', 'Codex')


def test_launchers_never_uses_a_shell():
    from pathlib import Path

    source = Path(launchers.__file__).read_text(encoding='utf-8')
    assert 'shell=True' not in source


# ─── citação para o cmd.exe (injeção de metacaractere) ────────────────────

@pytest.mark.parametrize('path,expected', [
    (r'C:\Users\ana\codex.exe', r'C:\Users\ana\codex.exe'),
    (r'C:\Program Files\Codex\codex.exe', r'"C:\Program Files\Codex\codex.exe"'),
    (r'C:\Users\a&b\codex.exe', r'"C:\Users\a&b\codex.exe"'),
    (r'C:\x\a|b\codex.exe', r'"C:\x\a|b\codex.exe"'),
    (r'C:\x\a^b\codex.exe', r'"C:\x\a^b\codex.exe"'),
    (r'C:\x\100%\codex.exe', r'"C:\x\100%\codex.exe"'),
])
def test_console_executable_quotes_for_cmd(path, expected):
    """Popen cita para o CreateProcess; o cmd /k reanalisa com regras próprias."""
    assert launchers._console_executable(path) == expected


def test_console_executable_never_leaves_a_metacharacter_unquoted():
    import string

    for character in string.printable:
        if not character.strip():
            continue
        rendered = launchers._console_executable(f'C:\\x{character}y\\e.exe')
        if character in launchers._CMD_METACHARS:
            assert rendered.startswith('"') and rendered.endswith('"'), character


def test_console_executable_doubles_embedded_quotes():
    assert launchers._console_executable('C:\\a"b\\e.exe') == '"C:\\a""b\\e.exe"'
