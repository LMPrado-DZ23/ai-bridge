"""Modo navegador: a mesma UI, servida por HTTP local, quando não há janela nativa.

Motivo real: em máquinas sem o runtime .NET que o `pythonnet` exige, `pywebview`
não abre (medido: `Failed to resolve Python.Runtime.Loader.Initialize`). Sem esta
saída, o aplicativo simplesmente não roda — a proxy funciona, a interface não.

Segurança, porque aqui existe uma superfície HTTP:

* bind **somente** em `127.0.0.1`, porta efêmera;
* a página só é servida com o token na URL (`/?t=...`) e o token é injetado no HTML;
* `POST /api/<método>` exige o cabeçalho `X-Bridge-Token` — um site aberto no
  navegador não consegue definir esse cabeçalho sem passar por preflight CORS, e
  não há CORS liberado aqui: isso fecha CSRF;
* só métodos **públicos** do `Bridge` são expostos (nada de atributo privado);
* `Referrer-Policy: no-referrer` para o token não vazar por link externo.
"""
from __future__ import annotations

import inspect
import os
import secrets
import threading
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

TOKEN_HEADER = 'X-Bridge-Token'
UI_DIR = Path(__file__).parent / 'ui'
# Chamadas de janela não fazem sentido no navegador; responder ok evita toast de erro.
NOOP_METHODS = frozenset({
    'resize_window', 'minimize', 'toggle_maximize', 'close_window', 'start_drag',
    'set_tray', 'set_window', 'quit_window',
})
MAX_BODY = 4 * 1024 * 1024
# A UI referencia os arquivos por caminho relativo (`app.js`, `assets/...`), como
# fazia em `file://`. Servir da raiz mantém o HTML intacto.
ALLOWED_SUFFIXES = frozenset({'.html', '.css', '.js', '.svg', '.png', '.jpg', '.jpeg',
                              '.ico', '.webp', '.woff', '.woff2', '.json'})


def create_ui_app(bridge, token: str) -> Flask:
    """App Flask que serve a UI e expõe os métodos públicos do Bridge."""
    if not token:
        raise ValueError('token vazio')
    app = Flask(__name__, static_folder=None)
    app.config['MAX_CONTENT_LENGTH'] = MAX_BODY

    def _public_methods() -> dict:
        found = {}
        for name, member in inspect.getmembers(bridge.__class__, predicate=callable):
            if name.startswith('_'):
                continue
            if inspect.isfunction(member):
                found[name] = getattr(bridge, name)
        return found

    @app.after_request
    def _headers(response):
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        # App local: cache de asset serve UI velha depois de atualizar o aplicativo.
        if not request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/healthz')
    def healthz():
        # O pid permite a outra instância confirmar que quem responde é a mesma
        # dona do runtime.json, sem depender de API de processo do sistema.
        return jsonify({'ok': True, 'mode': 'browser', 'pid': os.getpid()})

    @app.get('/')
    def index():
        if not secrets.compare_digest(request.args.get('t', ''), token):
            return jsonify({'ok': False, 'error': 'token inválido'}), 403
        html = (UI_DIR / 'index.html').read_text(encoding='utf-8')
        # Precisa vir ANTES de qualquer <script src>: o app.js lê o token ao
        # carregar e instala o transporte HTTP nesse momento.
        inject = f'<script>window.__BRIDGE_TOKEN__ = {token!r};</script>'
        lowered = html.lower()
        at = lowered.find('<head>')
        if at >= 0:
            cut = at + len('<head>')
            html = html[:cut] + inject + html[cut:]
        else:
            html = inject + html
        return html, 200, {'Content-Type': 'text/html; charset=utf-8'}

    def _send(relative: str):
        # `send_from_directory` já recusa traversal; as checagens cobrem '..' e
        # extensões que não pertencem à UI.
        if '..' in Path(relative).parts:
            return jsonify({'ok': False, 'error': 'caminho inválido'}), 400
        if Path(relative).suffix.lower() not in ALLOWED_SUFFIXES:
            return jsonify({'ok': False, 'error': 'extensão não servida'}), 404
        return send_from_directory(UI_DIR, relative)

    @app.get('/ui/<path:relative>')
    def asset(relative: str):
        return _send(relative)

    @app.get('/<path:relative>')
    def asset_root(relative: str):
        """Caminho relativo usado pelo HTML (`app.js`, `assets/...`)."""
        if relative.startswith('api/'):
            return jsonify({'ok': False, 'error': 'use POST'}), 405
        return _send(relative)

    @app.post('/api/<method>')
    def call(method: str):
        if not secrets.compare_digest(request.headers.get(TOKEN_HEADER, ''), token):
            return jsonify({'ok': False, 'error': 'token inválido'}), 403
        if method in NOOP_METHODS:
            return jsonify({'ok': True, 'noop': True})
        target = _public_methods().get(method)
        if target is None:
            return jsonify({'ok': False, 'error': f'método indisponível: {method}'}), 404
        payload = request.get_json(silent=True) or {}
        args = payload.get('args') or []
        kwargs = payload.get('kwargs') or {}
        if not isinstance(args, list) or not isinstance(kwargs, dict):
            return jsonify({'ok': False, 'error': 'argumentos inválidos'}), 400
        try:
            result = target(*args, **kwargs)
        except TypeError as exc:          # assinatura errada vinda da UI
            return jsonify({'ok': False, 'error': f'argumentos: {exc}'}), 400
        except Exception as exc:          # noqa: BLE001 - a UI mostra o erro
            return jsonify({'ok': False, 'error': f'{type(exc).__name__}: {exc}'}), 200
        if isinstance(result, tuple):     # métodos devolvem (payload, status)?
            result = result[0]
        return jsonify(result if isinstance(result, dict) else {'ok': True, 'value': result})

    return app


class BrowserHost:
    """Servidor da UI em thread própria, com porta efêmera em loopback."""

    def __init__(self, bridge, *, host: str = '127.0.0.1', port: int = 0):
        self.token = secrets.token_urlsafe(24)
        self.app = create_ui_app(bridge, self.token)
        self._server = None
        self._thread = None
        self.host = host
        self.port = port

    def start(self) -> str:
        from werkzeug.serving import make_server

        self._server = make_server(self.host, self.port, self.app, threaded=True)
        self.port = self._server.server_port
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        daemon=True, name='ai-bridge-ui')
        self._thread.start()
        return self.url

    @property
    def url(self) -> str:
        return f'http://{self.host}:{self.port}/?t={self.token}'

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None
