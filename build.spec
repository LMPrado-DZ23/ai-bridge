# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for AI Bridge.
Build: pyinstaller build.spec
"""

from PyInstaller.utils.hooks import collect_all, collect_submodules


block_cipher = None

# pythonnet carrega clr_loader por importação dinâmica; declarar somente os
# módulos de topo deixa o bundle sem o loader em builds congelados.
PYTHONNET_IMPORTS = collect_submodules('pythonnet')
CLR_LOADER_IMPORTS = collect_submodules('clr_loader')
PYTHONNET_DATAS, PYTHONNET_BINARIES, _ = collect_all('pythonnet')
CLR_LOADER_DATAS, CLR_LOADER_BINARIES, _ = collect_all('clr_loader')

a = Analysis(
    ['entry.py'],
    pathex=[],
    binaries=PYTHONNET_BINARIES + CLR_LOADER_BINARIES,
    datas=[
        ('ai_bridge/ui', 'ai_bridge/ui'),
    ] + PYTHONNET_DATAS + CLR_LOADER_DATAS,
    hiddenimports=[
        # ciclo C: CLI, orquestração e contexto (importados sob demanda)
        'ai_bridge.context_exchange',
        'ai_bridge.review',
        'ai_bridge.consensus',
        'ai_bridge.workflow',
        'ai_bridge.workspaces',
        'flask',
        'werkzeug',
        'werkzeug.serving',
        'werkzeug.routing',
        'werkzeug.exceptions',
        'httpx',
        'httpcore',
        'webview',
        'webview.platforms.edgechromium',
        'webview.platforms.winforms',
        'webview.platforms.gtk',
        'webview.platforms.cocoa',
        'clr',
        'clr_loader',
        'pystray',
        'pystray._util',
        'PIL',
        'PIL.Image',
        'PIL.ImageDraw',
        'keyring',
        'keyring.core',
        'keyring.backend',
        'keyring.errors',
        'keyring.backends',
        'keyring.backends.Windows',
        'keyring.backends.macOS',
        'keyring.backends.SecretService',
        'keyring.backends.kwallet',
        'keyring.backends.fail',
        'jaraco.classes',
        'jaraco.functools',
        'jaraco.context',
        # Módulos importados sob demanda (dentro de funções): sem esta lista o
        # PyInstaller pode omiti-los do bundle e a tela Agentes quebra no .exe.
        'ai_bridge.agent_registry',
        'ai_bridge.dsh_import',
        'ai_bridge.discovery',
        'ai_bridge.responses_api',
        'ai_bridge.oauth_login',
        'ai_bridge.eventlog',
        'ai_bridge.routing',
        'ai_bridge.compat',
    ] + PYTHONNET_IMPORTS + CLR_LOADER_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'numpy', 'PyQt5', 'PyQt6'],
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
    a.datas,
    [],
    name='AI-Bridge',
    icon='ai_bridge/ui/assets/icons/ai-bridge.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    exclude_binaries=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# Python.NET/pywebview precisam dos DLLs e arquivos do runtime em caminhos
# reais. Um bundle one-file extrai tudo para _MEI temporário e falha ao
# inicializar Python.Runtime; o modo onedir mantém o layout suportado.
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    name='AI-Bridge',
)
