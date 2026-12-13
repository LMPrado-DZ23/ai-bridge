"""Gera o instalador Windows (NSIS) com a versão lida de `ai_bridge/version.py`.

Falha com mensagem acionável quando falta peça — nunca gera artefato pela metade:

| código | significado |
|---|---|
| 0 | instalador gerado |
| 3 | `dist/AI-Bridge/AI-Bridge.exe` ausente (rode `pyinstaller build.spec`) |
| 4 | `makensis` não encontrado (instale o NSIS 3) |
| 5 | `makensis` falhou |

Uso:
    python scripts/build_installer.py [--dist dist] [--out dist/AI-Bridge-Setup.exe]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'installer' / 'ai-bridge.nsi'
EXIT_OK = 0
EXIT_MISSING_EXE = 3
EXIT_MISSING_MAKENSIS = 4
EXIT_BUILD_FAILED = 5

_CANDIDATES = (
    Path(r'C:\Program Files (x86)\NSIS\makensis.exe'),
    Path(r'C:\Program Files\NSIS\makensis.exe'),
    Path('/usr/bin/makensis'),
    Path('/usr/local/bin/makensis'),
)


def app_version() -> str:
    sys.path.insert(0, str(ROOT))
    from ai_bridge import version
    return str(version.APP_VERSION)


def nsis_versions(version: str) -> tuple[str, str]:
    """NSIS quer `VIProductVersion` em X.Y.Z.W; os outros campos aceitam X.Y.Z."""
    parts = [chunk for chunk in str(version).split('.') if chunk.isdigit()]
    while len(parts) < 3:
        parts.append('0')
    short = '.'.join(parts[:3])
    return short, '.'.join(parts[:4] + ['0'] * (4 - len(parts[:4])))


def find_makensis(which=shutil.which) -> str:
    found = which('makensis')
    if found:
        return found
    for candidate in _CANDIDATES:
        if candidate.is_file():
            return str(candidate)
    return ''


def build(dist: Path, out: Path | None = None, *, which=shutil.which, run=subprocess.run,
          makensis: str | None = None) -> int:
    gui_dir = Path(dist) / 'AI-Bridge'
    exe = gui_dir / 'AI-Bridge.exe'
    # Compatibilidade de diagnóstico: builds antigos one-file continuam sendo
    # reconhecidos, mas o spec oficial gera o layout onedir acima.
    legacy_exe = Path(dist) / 'AI-Bridge.exe'
    if not exe.is_file() and legacy_exe.is_file():
        gui_dir = Path(dist)
        exe = legacy_exe
    if not exe.is_file():
        print(f'ERRO: {exe} não existe. Gere com: pyinstaller build.spec', file=sys.stderr)
        return EXIT_MISSING_EXE
    cli_dir = Path(dist) / 'ai-bridge-cli'
    cli = cli_dir / 'ai-bridge-cli.exe'
    legacy_cli = Path(dist) / 'ai-bridge-cli.exe'
    if cli.is_file() or legacy_cli.is_file():
        cli_file = cli if cli.is_file() else legacy_cli
        print(f'CLI: {cli_file} ({cli_file.stat().st_size / (1024 * 1024):.1f} MB) será embarcada')
    else:
        print('CLI: ausente (pyinstaller build_cli.spec) — instalador sai só com a GUI')

    tool = makensis or find_makensis(which)
    if not tool:
        print('ERRO: makensis (NSIS 3) não encontrado.\n'
              'Instale com: winget install NSIS.NSIS   (ou choco install nsis)\n'
              'Depois rode este script de novo.', file=sys.stderr)
        return EXIT_MISSING_MAKENSIS

    short, full = nsis_versions(app_version())
    command = [tool, f'-DAPP_VERSION={short}', f'-DAPP_VERSION4={full}']
    output_path = Path(out).resolve() if out else None
    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        command.append(f'-DOUTFILE={output_path}')
    command.append(str(SCRIPT))

    print(' '.join(command))
    completed = run(command, cwd=str(ROOT))
    if getattr(completed, 'returncode', 1) != 0:
        print(f'ERRO: makensis terminou com código {completed.returncode}', file=sys.stderr)
        return EXIT_BUILD_FAILED

    artefact = output_path or (Path(dist) / 'AI-Bridge-Setup.exe')
    if not artefact.is_file():
        print(f'ERRO: instalador não foi gerado em {artefact}', file=sys.stderr)
        return EXIT_BUILD_FAILED
    digest = hashlib.sha256(artefact.read_bytes()).hexdigest().upper()
    print(f'instalador: {artefact} ({artefact.stat().st_size / (1024 * 1024):.1f} MB)')
    print(f'sha256: {digest}')
    return EXIT_OK


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Gera o instalador Windows (NSIS).')
    parser.add_argument('--dist', default=str(ROOT / 'dist'))
    parser.add_argument('--out', default=None)
    args = parser.parse_args(argv)
    if os.environ.get('AI_BRIDGE_INSTALLER_DRYRUN') == '1':
        short, full = nsis_versions(app_version())
        print(f'versão: {short} (VIProductVersion {full})')
        print(f'makensis: {find_makensis() or "AUSENTE"}')
        return EXIT_OK
    return build(Path(args.dist), args.out)


if __name__ == '__main__':
    raise SystemExit(main())
