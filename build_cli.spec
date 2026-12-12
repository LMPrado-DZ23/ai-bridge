# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec para o binário de **linha de comando**.

`build.spec` gera `AI-Bridge.exe` com `console=False` (GUI). Sem console,
`sys.stdout` não é confiável e a CLI não funciona — medido: `doctor --json`
travou com exit -1 e zero bytes. Este spec gera um executável separado, com
console de verdade.

Build: pyinstaller build_cli.spec
"""

from PyInstaller.utils.hooks import collect_all, collect_submodules


block_cipher = None

PYTHONNET_IMPORTS = collect_submodules('pythonnet')
CLR_LOADER_IMPORTS = collect_submodules('clr_loader')
PYTHONNET_DATAS, PYTHONNET_BINARIES, _ = collect_all('pythonnet')
CLR_LOADER_DATAS, CLR_LOADER_BINARIES, _ = collect_all('clr_loader')

a = Analysis(
    ['cli_entry.py'],
    pathex=[],
    binaries=PYTHONNET_BINARIES + CLR_LOADER_BINARIES,
    datas=PYTHONNET_DATAS + CLR_LOADER_DATAS,
    hiddenimports=[
        'ai_bridge.cli',
        'ai_bridge.agent_registry',
        'ai_bridge.agent_jobs',
        'ai_bridge.execution_policy',
        'ai_bridge.runtime',
        'ai_bridge.supervisor',
        'ai_bridge.adapters',
        'ai_bridge.adapters.execution',
        'ai_bridge.adapters.capabilities',
        'ai_bridge.adapters.contract',
        'ai_bridge.adapters.wrappers',
        'ai_bridge.adapters.procs',
        'ai_bridge.adapters.process_runner',
        'ai_bridge.context_exchange',
        'ai_bridge.review',
        'ai_bridge.consensus',
        'ai_bridge.workflow',
        'ai_bridge.workspaces',
        'ai_bridge.mcp_server',
        'ai_bridge.config',
        'ai_bridge.oauth',
        'ai_bridge.eventlog',
        'flask',
        'werkzeug',
        'httpx',
        'keyring',
        'keyring.backends',
        'keyring.backends.Windows',
        'keyring.backends.macOS',
        'keyring.backends.SecretService',
        'keyring.backends.fail',
    ] + PYTHONNET_IMPORTS + CLR_LOADER_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Sem GUI neste binário: nada de webview/tray/PIL para manter o tamanho baixo.
    excludes=['tkinter', 'matplotlib', 'numpy', 'PyQt5', 'PyQt6',
              'webview', 'pystray', 'PIL'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    [],
    [],
    a.datas,
    [],
    name='ai-bridge-cli',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    exclude_binaries=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# Manter o layout onedir evita que Python.NET tente inicializar a partir do
# diretório temporário _MEI de um bundle one-file no Windows.
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    name='ai-bridge-cli',
    contents_directory='_cli_internal',
)
