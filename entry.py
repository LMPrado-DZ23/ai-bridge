import sys
import logging
import os
import threading
import time
from pathlib import Path

logging.basicConfig(level=logging.WARNING)


def _startup_trace(message: str) -> None:
    """Write opt-in, secret-free startup phases for packaged-app diagnosis."""
    target = os.environ.get('AI_BRIDGE_STARTUP_LOG')
    if not target:
        return
    try:
        with open(target, 'a', encoding='utf-8') as stream:
            stream.write(f'{time.strftime("%Y-%m-%dT%H:%M:%S%z")} {message}\n')
    except OSError:
        pass


def _ui_url() -> str:
    if getattr(sys, 'frozen', False):
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base = Path(__file__).parent
    return (base / 'ai_bridge' / 'ui' / 'index.html').as_uri()


def _make_tray_image():
    """Load the same branded AI Bridge icon used by the Windows executable."""
    from PIL import Image, ImageDraw
    icon_path = _brand_icon_path()
    try:
        with Image.open(icon_path) as source:
            return source.convert('RGBA').resize((64, 64), Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        # Keep the tray usable if an installation is missing the optional icon asset.
        size = 64
        img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([1, 1, 62, 62], radius=18, fill=(18, 24, 42, 255), outline=(52, 61, 96, 255), width=2)
        d.line([(15, 38), (25, 28), (31, 26), (39, 30)], fill=(139, 140, 255, 255), width=5)
        d.line([(49, 26), (39, 36), (33, 38), (25, 34)], fill=(67, 215, 232, 255), width=5)
        d.ellipse([11, 34, 19, 42], fill=(139, 140, 255, 255))
        d.ellipse([45, 22, 53, 30], fill=(67, 215, 232, 255))
        return img


def _brand_icon_path() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).parent
    return base / 'ai_bridge' / 'ui' / 'assets' / 'icons' / 'ai-bridge.ico'


def _prepare_webview2_loader_path() -> None:
    """Prefer the WebView2 native loader matching the frozen process arch.

    pywebview adds all three NuGet runtime directories (ARM64, x64 and x86)
    to ``PATH``. In a PyInstaller bundle that order can make Windows probe an
    incompatible loader before the native one, delaying or preventing the
    WinForms/WebView2 window from being created. Put the matching directory
    first while leaving the source and non-Windows paths untouched.
    """
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
        return
    import platform

    machine = platform.machine().lower()
    if 'arm64' in machine:
        arch = 'win-arm64'
    elif machine in {'amd64', 'x86_64', 'x64'}:
        arch = 'win-x64'
    else:
        arch = 'win-x86'
    native = Path(sys._MEIPASS) / 'webview' / 'lib' / 'runtimes' / arch / 'native'  # type: ignore[attr-defined]
    if native.is_dir():
        current = os.environ.get('PATH', '')
        prefix = str(native)
        if not current.lower().startswith(prefix.lower() + os.pathsep.lower()):
            os.environ['PATH'] = prefix + os.pathsep + current


def _prepare_dotnet_runtime() -> None:
    """Keep the Windows desktop runtime discoverable without forcing CoreCLR.

    pywebview's WinForms backend uses the Windows .NET Framework runtime on
    Windows. Forcing CoreCLR breaks older WinForms/WebView2 interop types such
    as ``ContextMenu`` on modern .NET Desktop installations.
    """
    if sys.platform != 'win32':
        return
    candidates = (
        Path(r'C:\Program Files\dotnet'),
        Path(r'C:\Program Files (x86)\dotnet'),
    )
    for root in candidates:
        if (root / 'dotnet.exe').is_file():
            os.environ.setdefault('DOTNET_ROOT', str(root))
            current = os.environ.get('PATH', '')
            prefix = str(root)
            if not current.lower().startswith(prefix.lower() + os.pathsep.lower()):
                os.environ['PATH'] = prefix + os.pathsep + current
            return


def _work_area() -> tuple[int, int] | None:
    """Área útil da tela (sem a barra de tarefas), para não abrir fora do monitor."""
    if sys.platform != 'win32':
        return None
    try:
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        if not ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return None
        return (rect.right - rect.left, rect.bottom - rect.top)
    except Exception:
        return None


def _set_app_user_model_id():
    """Agrupa a janela com o próprio app no Windows (ícone/nome da barra)."""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('DZ23.AIBridge.1')
    except Exception:
        pass


def _apply_brand_icon(window):
    """Troca o ícone da janela (barra de tarefas) pelo ícone do AI Bridge.

    Rodando do fonte com pythonw.exe, o Windows usa o ícone do interpretador;
    definir o Icon do formulário WinForms corrige isso.
    """
    icon = _brand_icon_path()
    if not icon.is_file():
        return
    try:
        native = getattr(window, 'native', None)
        if native is None:
            return
        from System.Drawing import Icon  # type: ignore[import]
        native.Icon = Icon(str(icon))
    except Exception:
        pass


def _log_crash(exc: BaseException) -> str:
    """Grava o traceback em arquivo: build de janela não tem stderr.

    Sem isso, uma falha no executável aparece só como caixa "Error" do PyInstaller
    e não há o que investigar depois.
    """
    import traceback

    target = os.environ.get('AI_BRIDGE_CRASH_LOG') or ''
    path = Path(target) if target else Path.home() / '.ai-bridge' / 'crash.log'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(time.strftime('\n=== %Y-%m-%d %H:%M:%S ===\n'))
            handle.write(''.join(traceback.format_exception(
                type(exc), exc, exc.__traceback__)))
        return str(path)
    except Exception:  # noqa: BLE001 - registrar nunca pode mascarar o erro original
        return ''


def _say(message: str) -> None:
    """`print` que não quebra em build de janela, onde `sys.stdout` é None."""
    stream = sys.stdout
    if stream is None:
        return
    try:
        print(message, flush=True)
    except Exception:  # noqa: BLE001 - saída é conveniência, não requisito
        pass


def _announce(url: str, *, dialog: bool = True) -> None:
    """Mostra a URL. Diálogo só quando não há console **e** é a instância primária.

    Numa segunda execução o app já está na tela: abrir um modal ali só atrapalha
    (e `webbrowser.open` devolve False com frequência mesmo tendo aberto).
    """
    _say(f'AI Bridge rodando em {url}')
    _say('Feche esta janela (Ctrl+C) para encerrar.')
    if sys.stdout is not None or not dialog:
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            f'O AI Bridge está rodando no seu navegador.\n\n{url}\n\n'
            'Se a aba não abriu, cole este endereço no navegador.',
            'AI Bridge',
            0x40,  # MB_ICONINFORMATION
        )
    except Exception:  # noqa: BLE001 - sem diálogo ainda resta a URL no log
        pass


def _run_browser_fallback(bridge, reason: str, stop_event=None) -> int:
    """Última linha de defesa: servir a UI por HTTP local e abrir o navegador.

    Acontece quando `pywebview` não consegue abrir janela (falta o runtime .NET do
    `pythonnet`, por exemplo). Sem isso o aplicativo não roda de jeito nenhum.
    """
    import webbrowser

    from ai_bridge import single_instance
    from ai_bridge.browser_mode import BrowserHost

    logging.getLogger('ai_bridge').warning(
        'janela nativa indisponível (%s); abrindo no navegador', reason)

    # Abrir o app duas vezes não deve criar duas instâncias: reaproveita a viva.
    adopted = single_instance.adopt_existing()
    if adopted:
        _say(f'AI Bridge já está rodando em {adopted}')
        try:
            webbrowser.open(adopted)
        except Exception:  # noqa: BLE001 - a instância já está aberta
            pass
        return 0

    host = BrowserHost(bridge)
    url = host.start()
    try:
        single_instance.write_state(port=host.port, token=host.token)
    except Exception:  # noqa: BLE001 - sem o arquivo ainda funciona, só não deduplica
        logging.getLogger('ai_bridge').debug('não foi possível gravar runtime.json')
    try:
        opened = webbrowser.open(url)
    except Exception:  # noqa: BLE001 - sem navegador padrão: a URL é mostrada assim mesmo
        opened = False
    if not opened:
        _announce(url)
    else:
        _say(f'AI Bridge rodando em {url}')
        _say('Feche esta janela (Ctrl+C) para encerrar.')
    try:
        while stop_event is None or not stop_event.is_set():
            time.sleep(1)
    except KeyboardInterrupt:
        single_instance.clear_state()
        host.stop()
        return 0
    finally:
        if stop_event is not None:
            single_instance.clear_state()
            host.stop()


def main():
    # O executável é GUI (console=False): sem stdout confiável. A CLI vive no
    # pacote pip (`ai-bridge ...`), não neste binário — ver docs/RELEASE.md.
    _startup_trace('main.enter')
    from ai_bridge import proxy
    from ai_bridge.bridge import Bridge

    _set_app_user_model_id()

    # Start proxy before creating the window so the port is ready
    proxy.start()
    _startup_trace('proxy.ready')

    # `--browser` força o modo navegador mesmo quando a janela nativa existe.
    if '--browser' in sys.argv:
        bridge = Bridge()
        bridge.reconcile_proxy_clients()
        try:
            bridge.recover_jobs()
        except Exception:
            pass
        return _run_browser_fallback(bridge, 'pedido com --browser')

    native_reason = ''
    try:
        _prepare_dotnet_runtime()
        _prepare_webview2_loader_path()
        _startup_trace('runtime.prepared')
        import webview  # type: ignore[import]
        _startup_trace('webview.imported')
        try:
            import webview.platforms.winforms  # type: ignore[import]
            _startup_trace('winforms.imported')
        except BaseException as exc:
            detail = str(exc).replace('\r', ' ').replace('\n', ' ')[:500]
            _startup_trace(f'winforms.error {type(exc).__name__}: {detail}')
    except Exception as exc:  # noqa: BLE001 - cai para o modo navegador
        bridge = Bridge()
        bridge.reconcile_proxy_clients()
        try:
            bridge.recover_jobs()
        except Exception:
            pass
        return _run_browser_fallback(bridge, native_reason or f'{type(exc).__name__}: {exc}')

    # Try the native window in both source and frozen builds.  The browser mode
    # remains available through the explicit ``--browser`` flag and through the
    # bounded watchdog below when the native backend cannot become visible.
    # Both modes use the same proxy, Bridge API, token and UI assets.
    bridge = Bridge()
    bridge.reconcile_proxy_clients()
    try:
        bridge.recover_jobs()
    except Exception:
        pass
    # "--tray" abre direto na bandeja (sem janela), para atalho do menu Iniciar.
    start_hidden = any(arg in sys.argv for arg in ('--tray', '--hidden'))

    # Janela alta e estreita (destinos um embaixo do outro), limitada à área útil
    # do monitor para nunca abrir parte fora da tela. Continua redimensionável
    # pelo grip no canto inferior direito ou pelos botões de tamanho.
    width, height = 700, 1450
    area = _work_area()
    if area:
        width = min(width, max(560, area[0] - 40))
        height = min(height, max(520, area[1] - 40))

    window = webview.create_window(
        title='AI Bridge',
        url=_ui_url(),
        js_api=bridge,
        width=width,
        height=height,
        min_size=(560, 480),
        resizable=True,
        frameless=True,
        easy_drag=False,
        hidden=start_hidden,
        background_color='#0c0c10',
    )
    _startup_trace('window.created')

    # A frozen pythonnet/WebView2 backend can remain alive without ever
    # exposing a WinForms handle. Keep the proxy usable by opening the same UI
    # in the system browser after a bounded wait; normal native startup cancels
    # this watchdog as soon as the window is shown.
    native_stop = threading.Event()
    try:
        timeout = float(os.environ.get('AI_BRIDGE_NATIVE_START_TIMEOUT', '30'))
    except ValueError:
        timeout = 30.0

    def _native_ready():
        native_stop.set()

    window.events.before_show += _native_ready

    def _native_watchdog():
        if native_stop.wait(max(1.0, timeout)):
            return
        _run_browser_fallback(bridge, 'tempo limite da janela nativa', native_stop)

    threading.Thread(target=_native_watchdog, daemon=True,
                     name='ai-bridge-native-watchdog').start()

    bridge.set_window(window)

    # ── System tray ───────────────────────────────────────────────────────────
    tray = None
    try:
        import pystray  # type: ignore[import]

        def _show(_icon=None, _item=None):
            window.show()

        def _quit(_icon=None, _item=None):
            bridge.quit()

        def _proxy_status(_item=None):
            port = proxy.get_port()
            return f'Proxy ativo · porta {port}' if port else 'Proxy parado'

        tray = pystray.Icon(
            'ai-bridge',
            _make_tray_image(),
            'AI Bridge',
            pystray.Menu(
                pystray.MenuItem('Abrir AI Bridge', _show, default=True),
                pystray.MenuItem(_proxy_status, None, enabled=False),
                pystray.MenuItem('Sair', _quit),
            ),
        )
        bridge.set_tray(tray)

        # Native close (including ALT+F4) exits instead of leaving a hidden process.
        def _on_closing():
            nonlocal tray
            current_tray, tray = tray, None
            if current_tray:
                try:
                    current_tray.stop()
                except Exception:
                    pass
            return True

        window.events.closing += _on_closing

        window.events.loaded += lambda: _apply_brand_icon(window)
        threading.Thread(target=tray.run, daemon=True, name='ai-bridge-tray').start()
    except ImportError:
        pass  # pystray/PIL unavailable — close button destroys the window normally

    try:
        gui_name = os.environ.get('PYWEBVIEW_GUI')
        if not gui_name and sys.platform == 'win32':
            gui_name = 'winforms'
        _startup_trace(f'webview.start gui={gui_name or "auto"}')
        start_options = {'debug': ('--debug' in sys.argv)}
        if gui_name:
            start_options['gui'] = gui_name
        webview.start(**start_options)
        _startup_trace('webview.stopped')
    except Exception as exc:  # noqa: BLE001 - ex.: pythonnet sem runtime .NET
        detail = str(exc).replace('\r', ' ').replace('\n', ' ')[:500]
        _startup_trace(f'webview.error {type(exc).__name__}: {detail}')
        if tray:
            try:
                tray.stop()
            except Exception:
                pass
        return _run_browser_fallback(bridge, native_reason or f'{type(exc).__name__}: {exc}')

    native_stop.set()
    if tray:
        tray.stop()


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - registrar antes de morrer
        _log_crash(exc)
        raise
