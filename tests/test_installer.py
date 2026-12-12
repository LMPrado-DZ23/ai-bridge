"""Instalador (F8): script NSIS e build verificáveis sem o NSIS instalado."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NSI = ROOT / 'installer' / 'ai-bridge.nsi'
SCRIPT = ROOT / 'scripts' / 'build_installer.py'


def load_builder():
    spec = importlib.util.spec_from_file_location('build_installer', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def builder():
    return load_builder()


# ─── script NSIS ───────────────────────────────────────────────────────────

def test_script_exists_and_is_unicode():
    text = NSI.read_text(encoding='utf-8')
    assert 'Unicode true' in text
    assert 'MUI2.nsh' in text


def test_version_is_never_hardcoded():
    text = NSI.read_text(encoding='utf-8')
    assert '"latest"' not in text
    assert '!ifndef APP_VERSION' in text
    assert '!error' in text


def test_install_is_per_user_with_consistent_shell_context():
    """RequestExecutionLevel user sem SetShellVarContext current criaria
    atalhos em all-users — inconsistente com instalação por usuário."""
    text = NSI.read_text(encoding='utf-8')
    assert 'RequestExecutionLevel user' in text
    assert text.count('SetShellVarContext current') == 4   # core, desktop, autostart + uninstall


def test_uninstall_removes_autostart_and_shortcuts():
    text = NSI.read_text(encoding='utf-8')
    uninstall = text[text.index('Section "Uninstall"'):]
    for token in ('DeleteRegValue HKCU "${RUN_KEY}"', 'Delete "$SMPROGRAMS',
                  'Delete "$DESKTOP', 'WriteUninstaller'):
        assert token in text, token
    assert 'DeleteRegValue HKCU "${RUN_KEY}" "AI Bridge"' in uninstall


def test_autostart_is_opt_in_by_default():
    text = NSI.read_text(encoding='utf-8')
    assert 'Function .onInit' in text
    assert 'SectionSetFlags ${SecAutostart} 0' in text


def test_referenced_assets_exist():
    text = NSI.read_text(encoding='utf-8')
    assert '${ROOT}\\dist\\${APP_EXE}' in text
    assert (ROOT / 'ai_bridge' / 'ui' / 'assets' / 'icons' / 'ai-bridge.ico').is_file()


def test_script_has_no_absolute_personal_paths():
    text = NSI.read_text(encoding='utf-8')
    assert 'C:\\Users\\' not in text
    assert '${__FILEDIR__}' in text


def test_output_can_be_overridden_for_ci():
    text = NSI.read_text(encoding='utf-8')
    assert '!ifdef OUTFILE' in text


# ─── build script ──────────────────────────────────────────────────────────

def test_nsis_versions(builder):
    assert builder.nsis_versions('1.0.0') == ('1.0.0', '1.0.0.0')
    assert builder.nsis_versions('2.3') == ('2.3.0', '2.3.0.0')
    assert builder.nsis_versions('1.2.3.4') == ('1.2.3', '1.2.3.4')


def test_version_comes_from_the_package(builder):
    from ai_bridge import version
    assert builder.app_version() == version.APP_VERSION


def test_find_makensis_uses_path_first(builder):
    assert builder.find_makensis(lambda name: '/opt/nsis/makensis') == '/opt/nsis/makensis'


def test_find_makensis_returns_empty_when_nothing_exists(builder, monkeypatch):
    monkeypatch.setattr(builder, '_CANDIDATES', ())
    assert builder.find_makensis(lambda name: None) == ''



def test_missing_exe_exits_3(builder, tmp_path, capsys):
    code = builder.build(tmp_path, which=lambda name: 'makensis')
    assert code == builder.EXIT_MISSING_EXE
    assert 'pyinstaller build.spec' in capsys.readouterr().err


def test_missing_makensis_exits_4(builder, tmp_path, capsys, monkeypatch):
    (tmp_path / 'AI-Bridge.exe').write_bytes(b'MZ')
    monkeypatch.setattr(builder, '_CANDIDATES', ())
    code = builder.build(tmp_path, which=lambda name: None)
    assert code == builder.EXIT_MISSING_MAKENSIS
    assert 'NSIS' in capsys.readouterr().err


def test_successful_build_reports_hash(builder, tmp_path, capsys):
    (tmp_path / 'AI-Bridge.exe').write_bytes(b'MZ')

    class Done:
        returncode = 0

    def fake_run(command, cwd=None):
        (tmp_path / 'AI-Bridge-Setup.exe').write_bytes(b'installer-bytes')
        return Done()

    code = builder.build(tmp_path, which=lambda name: 'makensis', run=fake_run)
    out = capsys.readouterr().out
    assert code == builder.EXIT_OK
    assert 'sha256:' in out
    assert 'instalador:' in out


def test_output_path_is_absolute_for_nsis(builder, tmp_path):
    (tmp_path / 'AI-Bridge.exe').write_bytes(b'MZ')

    class Done:
        returncode = 0

    commands = []

    def fake_run(command, cwd=None):
        commands.append(command)
        output = Path(command[-2].split('=', 1)[1])
        output.write_bytes(b'installer-bytes')
        return Done()

    relative = tmp_path / 'nested' / 'AI-Bridge-Setup.exe'
    assert builder.build(tmp_path, relative, which=lambda name: 'makensis', run=fake_run) == builder.EXIT_OK
    assert any(str(relative.resolve()) in item for item in commands[0])


def test_failed_makensis_exits_5(builder, tmp_path, capsys):
    (tmp_path / 'AI-Bridge.exe').write_bytes(b'MZ')

    class Failed:
        returncode = 2

    code = builder.build(tmp_path, which=lambda name: 'makensis',
                         run=lambda command, cwd=None: Failed())
    assert code == builder.EXIT_BUILD_FAILED


def test_dry_run_reports_version_without_building(builder, monkeypatch, capsys):
    monkeypatch.setenv('AI_BRIDGE_INSTALLER_DRYRUN', '1')
    assert builder.main([]) == builder.EXIT_OK
    out = capsys.readouterr().out
    assert 'versão:' in out
    assert 'makensis:' in out


def test_builder_never_uses_a_shell():
    source = SCRIPT.read_text(encoding='utf-8')
    assert 'shell=True' not in source
    if sys.platform == 'win32':
        assert 'makensis' in source


def test_entry_has_no_cli_dispatch():
    """O binário é GUI: CLI dentro dele travava por falta de stdout (medido)."""
    source = (ROOT / 'entry.py').read_text(encoding='utf-8')
    assert 'CLI_COMMANDS' not in source
    assert 'from ai_bridge.cli import' not in source
    assert 'def main():' in source


def test_spec_does_not_bundle_the_cli_or_a_console_window():
    spec = (ROOT / 'build.spec').read_text(encoding='utf-8')
    assert "'ai_bridge.cli'" not in spec
    assert 'console=False' in spec


def test_gui_bundle_includes_the_webview2_backend():
    spec = (ROOT / 'build.spec').read_text(encoding='utf-8')
    assert "'webview.platforms.edgechromium'" in spec


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows loader search path')
def test_frozen_gui_prefers_matching_webview2_loader(monkeypatch, tmp_path):
    import entry

    native = tmp_path / 'webview' / 'lib' / 'runtimes' / 'win-x64' / 'native'
    native.mkdir(parents=True)
    monkeypatch.setattr(entry.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(entry.sys, '_MEIPASS', str(tmp_path), raising=False)
    monkeypatch.setenv('PATH', 'C:\\Windows\\System32')

    entry._prepare_webview2_loader_path()

    assert entry.os.environ['PATH'].startswith(str(native) + entry.os.pathsep)


def test_frozen_gui_exposes_dotnet_runtime(monkeypatch, tmp_path):
    import entry

    root = tmp_path / 'dotnet'
    root.mkdir()
    (root / 'dotnet.exe').write_bytes(b'fake')
    monkeypatch.setattr(entry.sys, 'platform', 'win32')
    monkeypatch.setattr(entry.sys, 'frozen', True, raising=False)
    monkeypatch.setenv('PATH', 'C:\\Windows\\System32')
    monkeypatch.delenv('DOTNET_ROOT', raising=False)
    monkeypatch.delenv('PYTHONNET_RUNTIME', raising=False)
    monkeypatch.setattr(entry, 'Path', lambda value: root)
    entry._prepare_dotnet_runtime()
    assert entry.os.environ['DOTNET_ROOT'] == str(root)
    assert entry.os.environ['PATH'].startswith(str(root) + entry.os.pathsep)
    assert 'PYTHONNET_RUNTIME' not in entry.os.environ


def test_frozen_gui_attempts_native_window_by_default():
    source = Path('entry.py').read_text(encoding='utf-8')
    assert "modo navegador padrão no executável congelado" not in source
    assert "AI_BRIDGE_FORCE_NATIVE" not in source
    assert "'pedido com --browser'" in source
    assert "'tempo limite da janela nativa'" in source


def test_release_documents_both_binaries():
    """GUI sem console e CLI em binário próprio: o documento precisa dizer os dois."""
    text = (ROOT / 'docs' / 'RELEASE.md').read_text(encoding='utf-8')
    assert 'Dois executáveis' in text
    assert 'ai-bridge-cli.exe' in text
    assert 'build_cli.spec' in text
    assert 'GUI' in text                     # binário sem console
    assert 'console de verdade' in text      # binário da CLI
    assert 'pip install dz23aibridge' in text


# ─── binário de CLI separado (console=True) ───────────────────────────────

def test_cli_spec_exists_with_console_enabled():
    spec = (ROOT / 'build_cli.spec').read_text(encoding='utf-8')
    assert 'console=True' in spec
    assert "name='ai-bridge-cli'" in spec
    assert 'cli_entry.py' in spec


def test_cli_entry_delegates_to_the_cli_module():
    text = (ROOT / 'cli_entry.py').read_text(encoding='utf-8')
    assert 'from ai_bridge.cli import main' in text
    assert 'SystemExit(main(' in text


def test_gui_spec_stays_windowed():
    """A GUI não pode ganhar console: a CLI tem binário próprio."""
    spec = (ROOT / 'build.spec').read_text(encoding='utf-8')
    assert 'console=False' in spec
    assert 'console=True' not in spec


def test_installer_ships_the_cli_when_present():
    nsi = NSI.read_text(encoding='utf-8')
    assert 'CLI_EXE' in nsi
    assert '!if /FileExists' in nsi
    assert 'Delete "$INSTDIR\\${CLI_EXE}"' in nsi


def test_builder_reports_the_cli_artifact():
    source = SCRIPT.read_text(encoding='utf-8')
    assert 'ai-bridge-cli.exe' in source
    assert 'build_cli.spec' in source


def test_portable_build_refuses_a_stray_executable(tmp_path):
    """Debug/console build em dist/ nao pode entrar no pacote (aconteceu uma vez)."""
    import importlib.util

    script = ROOT / 'scripts' / 'build_release_candidate.py'
    spec = importlib.util.spec_from_file_location('brc_guard', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'AI-Bridge.exe').write_bytes(b'x')
    (dist / 'ai-bridge-cli.exe').write_bytes(b'x')
    (dist / 'AI-Bridge-debug.exe').write_bytes(b'x')

    import pytest
    with pytest.raises(SystemExit) as excinfo:
        module.build_portable(tmp_path, tmp_path / 'release', '1.0.0')
    assert 'inesperado' in str(excinfo.value)


def test_portable_build_allows_the_release_installer_sidecar(tmp_path):
    import importlib.util

    script = ROOT / 'scripts' / 'build_release_candidate.py'
    spec = importlib.util.spec_from_file_location('brc_sidecar', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'AI-Bridge.exe').write_bytes(b'gui')
    (dist / 'ai-bridge-cli.exe').write_bytes(b'cli')
    (dist / 'AI-Bridge-Setup.exe').write_bytes(b'installer')
    archive = module.build_portable(tmp_path, tmp_path / 'release', '1.0.0')
    assert archive.is_file()
