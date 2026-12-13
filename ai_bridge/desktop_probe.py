"""Diagnóstico do desktop nativo — R6.

Causa raiz medida neste host (2026-12-01):

* `pywebview 6.2.1` no Windows usa o backend EdgeChromium/WinForms, que depende de
  `pythonnet` + um runtime .NET;
* `pythonnet 3.2.1` sem runtime acessível falha em `clr_loader.netfx` com
  `Failed to resolve Python.Runtime.Loader.Initialize`;
* forçar `PYTHONNET_RUNTIME=coreclr` falha antes: `Failed to create a .NET runtime
  (coreclr)` — e `dotnet` não existe neste PATH.

Ou seja: não é bug do app; falta o runtime que o backend precisa. Este módulo **detecta e
explica** em vez de deixar um traceback solto, e nunca finge que a janela foi testada.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SCHEMA = 'ai_bridge.desktop_probe/v1'

WEBVIEW2_GUID = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
WEBVIEW2_KEYS = (
    rf'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}',
    rf'SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}',
)


def _registry_value(key: str, nome: str = 'pv') -> str:
    if sys.platform != 'win32':
        return ''
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as chave:
            valor, _ = winreg.QueryValueEx(chave, nome)
            return str(valor)
    except OSError:
        return ''


def webview2_version() -> str:
    for chave in WEBVIEW2_KEYS:
        valor = _registry_value(chave)
        if valor:
            return valor
    return ''


def dotnet_runtime() -> dict:
    """Presença do runtime .NET: binário no PATH ou instalação conhecida."""
    caminho = shutil.which('dotnet')
    if caminho:
        return {'found': True, 'path': caminho}
    candidatos = [
        Path(r'C:\Program Files\dotnet\dotnet.exe'),
        Path(r'C:\Program Files (x86)\dotnet\dotnet.exe'),
    ]
    for candidato in candidatos:
        if candidato.is_file():
            return {'found': True, 'path': str(candidato), 'not_on_path': True}
    return {'found': False, 'path': ''}


def pythonnet_state() -> dict:
    """pythonnet instalado e capaz de carregar o runtime?"""
    from importlib.metadata import version

    def _versao(nome):
        try:
            return version(nome)
        except Exception:      # noqa: BLE001 - pacote ausente
            return ''

    estado = {'pythonnet': _versao('pythonnet'), 'clr_loader': _versao('clr-loader'),
              'pywebview': _versao('pywebview'), 'loads': False, 'error': ''}
    try:
        # O executável congelado não consegue inicializar o loader netfx com a
        # DLL Python.Runtime ao lado do bundle. O CoreCLR instalado pelo
        # Windows/.NET Desktop Runtime é compatível e continua sobrescrevível
        # por PYTHONNET_RUNTIME definido pelo usuário.
        if sys.platform == 'win32' and getattr(sys, 'frozen', False):
            os.environ.setdefault('PYTHONNET_RUNTIME', 'coreclr')
        # Use a API oficial do Python.NET. O shim legado ``clr.py`` pode não
        # ser importável em bundles PyInstaller, embora o runtime esteja
        # corretamente embarcado.
        import pythonnet

        pythonnet.load()
        estado['loads'] = True
    except Exception as exc:      # noqa: BLE001 - o erro é o diagnóstico
        estado['error'] = f'{type(exc).__name__}: {exc}'
    return estado


def probe() -> dict:
    """Retrato do que existe para abrir a janela nativa — sem abrir nada."""
    dotnet = dotnet_runtime()
    net = pythonnet_state()
    webview2 = webview2_version()

    motivos = []
    acoes = []
    if not net['loads']:
        motivos.append('pythonnet não carrega o runtime .NET')
        if not dotnet['found']:
            acoes.append('instalar .NET Desktop Runtime 8 (winget: Microsoft.DotNet.DesktopRuntime.8)')
        else:
            acoes.append('conferir a versão do .NET e PYTHONNET_RUNTIME (coreclr ou netfx)')
    if sys.platform == 'win32' and not webview2:
        motivos.append('WebView2 Runtime não encontrado no registro')
        acoes.append('instalar o WebView2 Runtime (winget: Microsoft.EdgeWebView2Runtime)')

    ok = net['loads'] and (sys.platform != 'win32' or bool(webview2))
    return {
        'ok': True,
        'schema': SCHEMA,
        'platform': sys.platform,
        'native_window_ready': bool(ok),
        'engine': os.environ.get('PYWEBVIEW_GUI', '') or 'auto',
        'dotnet': dotnet,
        'pythonnet': net,
        'webview2': webview2,
        'reasons': motivos,
        'actions': acoes,
        'fallback': 'modo navegador em 127.0.0.1 (o app continua utilizável)',
        'tested': False,      # sonda não abre janela: nunca é homologação
    }


def summary(payload: dict | None = None) -> str:
    dados = payload or probe()
    if dados['native_window_ready']:
        return 'janela nativa: pré-requisitos presentes (não testada por esta sonda)'
    motivos = '; '.join(dados['reasons']) or 'pré-requisito ausente'
    acoes = '; '.join(dados['actions'])
    return f'janela nativa indisponível: {motivos}. Ação: {acoes}. Fallback: {dados["fallback"]}'
