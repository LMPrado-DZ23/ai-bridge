"""
Local HTTP proxy that implements the Anthropic Messages API and routes to
OpenAI-compatible providers based on the model prefix.
"""
import json
import os
import re
import socket
import threading
import logging
import time
from contextlib import contextmanager

from flask import Flask, request, Response, jsonify, g
import httpx

from . import config as cfg
from . import oauth
from . import proxy_auth
from . import translate
from . import eventlog

app = Flask(__name__)
log = logging.getLogger(__name__)

# Reuse upstream connections in the real process. The compatibility branch
# deliberately keeps calling the module functions when tests monkeypatch them;
# this preserves deterministic unit tests without giving production the
# connection setup cost on every request.
_ORIGINAL_HTTPX_POST = httpx.post
_ORIGINAL_HTTPX_STREAM = httpx.stream
_HTTP_CLIENT_LOCK = threading.Lock()
_HTTP_CLIENT: httpx.Client | None = None


def _http_client() -> httpx.Client:
    global _HTTP_CLIENT
    with _HTTP_CLIENT_LOCK:
        if _HTTP_CLIENT is None:
            _HTTP_CLIENT = httpx.Client()
        return _HTTP_CLIENT


def _http_post(url: str, **kwargs):
    if httpx.post is not _ORIGINAL_HTTPX_POST:
        return httpx.post(url, **kwargs)
    return _http_client().post(url, **kwargs)


@contextmanager
def _http_stream(method: str, url: str, **kwargs):
    if httpx.stream is not _ORIGINAL_HTTPX_STREAM:
        with httpx.stream(method, url, **kwargs) as response:
            yield response
        return
    with _http_client().stream(method, url, **kwargs) as response:
        yield response

_thread: threading.Thread | None = None
_port: int | None = None

# ─── Métricas de execução (sem prompts, tokens ou credenciais) ─────────────────

_METRICS_LOCK = threading.Lock()
_EVENT_LIMIT = 50
# Corpo maior que isso não é uma requisição legítima de chat e não pode
# consumir a memória do processo.
MAX_CONTENT_LENGTH = 32 * 1024 * 1024
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH

# Navegador manda Origin; SDK local não. Sem allowlist, requisição de página
# web é recusada — impede que um site use a sessão do usuário via 127.0.0.1.
ALLOWED_ORIGINS_ENV = 'AI_BRIDGE_ALLOWED_ORIGINS'

_METRICS = {
    'requests': 0,
    'errors': 0,
    'latency_total_ms': 0.0,
    'by_path': {},
    'by_provider': {},
    'by_model': {},
    'events': [],
    'started_at': time.time(),
}


def _record_request(path: str, method: str, status: int, duration_ms: float,
                    provider: str = '', model: str = ''):
    with _METRICS_LOCK:
        _METRICS['requests'] += 1
        if status >= 400:
            _METRICS['errors'] += 1
        _METRICS['latency_total_ms'] += duration_ms
        _METRICS['by_path'][path] = _METRICS['by_path'].get(path, 0) + 1
        if provider:
            _METRICS['by_provider'][provider] = _METRICS['by_provider'].get(provider, 0) + 1
        if model:
            _METRICS['by_model'][model] = _METRICS['by_model'].get(model, 0) + 1
        _METRICS['events'].append({
            'ts': time.time(),
            'path': path,
            'method': method,
            'status': status,
            'ms': round(duration_ms, 1),
            'provider': provider,
            'model': model,
        })
        del _METRICS['events'][:-_EVENT_LIMIT]


def _allowed_origins() -> set[str]:
    raw = os.environ.get(ALLOWED_ORIGINS_ENV, '')
    return {item.strip().lower().rstrip('/') for item in raw.split(',') if item.strip()}


def _origin_allowed(origin: str) -> bool:
    """Sem `Origin` (SDK/CLI) é permitido; com `Origin`, só a allowlist."""
    if not origin:
        return True
    return origin.strip().lower().rstrip('/') in _allowed_origins()


def _is_loopback_host(host_header: str) -> bool:
    """Aceita apenas Host local: evita acesso/exposição por outro nome de máquina."""
    host = (host_header or '').split(':')[0].strip('[]').lower()
    return host in ('127.0.0.1', 'localhost', '::1')


@app.before_request
def _metrics_before():
    if not _is_loopback_host(request.host):
        return jsonify({'error': {'message': 'host não permitido; use 127.0.0.1', 'type': 'invalid_request_error'}}), 403
    if request.method == 'POST' and not _origin_allowed(request.headers.get('Origin', '')):
        return jsonify({'error': {
            'message': ('origem não autorizada; requisições de navegador são recusadas '
                        f'(defina {ALLOWED_ORIGINS_ENV} para liberar)'),
            'type': 'invalid_request_error'}}), 403
    # R1: loopback não é autorização. Todo request de inferência/modelos exige
    # credencial de cliente do AI Bridge (nunca a credencial do provedor).
    try:
        g._ab_token = proxy_auth.authenticate(request.headers, request.path)
    except proxy_auth.AuthError as exc:
        resposta = jsonify({'error': {'message': str(exc), 'type': exc.reason}})
        resposta.status_code = exc.status
        resposta.headers['WWW-Authenticate'] = 'Bearer realm="ai-bridge"'
        if exc.status == 429:
            resposta.headers['Retry-After'] = str(int(proxy_auth.RATE_WINDOW_SECONDS))
        return resposta
    g._ab_started = time.perf_counter()


@app.errorhandler(413)
def _payload_too_large(_error):
    return jsonify({'error': {'type': 'invalid_request_error',
                              'message': f'corpo acima de {MAX_CONTENT_LENGTH} bytes'}}), 413


@app.after_request
def _metrics_after(response):
    started = getattr(g, '_ab_started', None)
    if started is not None and request.path != '/health':
        provider, model = '', ''
        try:
            if request.method == 'POST' and request.is_json:
                payload = request.get_json(silent=True) or {}
                model = str(payload.get('model') or '')
                explicit = (request.headers.get('X-AI-Bridge-Provider')
                            or request.args.get('provider') or '').strip()
                provider = explicit or (model.split('/', 1)[0] if '/' in model else (model or ''))
        except Exception:
            provider, model = '', ''
        duration_ms = (time.perf_counter() - started) * 1000
        _record_request(request.path, request.method, response.status_code,
                        duration_ms, provider, model)
        eventlog.append({'ts': time.time(), 'path': request.path, 'method': request.method,
                         'status': response.status_code, 'ms': round(duration_ms, 1),
                         'provider': provider, 'model': model})
    return response


def get_metrics() -> dict:
    """Instantâneo agregado para a tela de monitoramento."""
    with _METRICS_LOCK:
        requests_total = _METRICS['requests']
        return {
            'ok': True,
            'requests': requests_total,
            'errors': _METRICS['errors'],
            'avg_ms': round(_METRICS['latency_total_ms'] / requests_total, 1) if requests_total else 0.0,
            'uptime_s': int(time.time() - _METRICS['started_at']),
            'by_path': dict(_METRICS['by_path']),
            'by_provider': dict(_METRICS['by_provider']),
            'by_model': dict(_METRICS['by_model']),
            'events': list(reversed(_METRICS['events'])),
        }


def reset_metrics():
    with _METRICS_LOCK:
        _METRICS.update({'requests': 0, 'errors': 0, 'latency_total_ms': 0.0,
                         'by_path': {}, 'by_provider': {}, 'by_model': {},
                         'events': [], 'started_at': time.time()})


# ─── Upstream helpers ──────────────────────────────────────────────────────────

def _redact_log(text: str) -> str:
    """Texto de log nunca carrega credencial colada em mensagem de destino."""
    try:
        from .context_exchange import redact

        return redact(str(text))[:300]
    except Exception:  # noqa: BLE001 - log não pode derrubar o pedido
        return ''


def _bad_request(exc) -> tuple:
    """Pedido malformado é 400 — nunca 500 com página HTML."""
    log.warning('pedido inválido: %s', exc)
    return jsonify({
        'type': 'error',
        'error': {'type': 'invalid_request_error',
                  'message': f'pedido inválido: {exc}'},
    }), 400



def _upstream_error_response(resp):
    """Repassa o erro do destino no formato que o cliente espera.

    Antes o corpo do upstream virava uma *string* dentro de `error.message`
    (`{"error":{"message":"{\"type\":\"error\",...}"}}`): duplamente codificado,
    ilegível na tela e nos logs do cliente. Se o destino já respondeu um erro
    estruturado, ele é devolvido íntegro com o mesmo status.
    """
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict) and ('error' in payload or payload.get('type') == 'error'):
        return jsonify(payload), resp.status_code
    return jsonify({
        'type': 'error',
        'error': {'type': 'api_error', 'message': (resp.text or '')[:500]},
    }), resp.status_code


def _auth_error(exc):
    """Credencial ausente é 401; destino mal configurado é 400 (erro do pedido)."""
    if isinstance(exc, oauth.DestinationError):
        return jsonify({
            'type': 'error',
            'error': {'type': 'invalid_request_error', 'message': str(exc)},
            'error_msg': str(exc),
        }), 400
    return jsonify({
        'type': 'error',
        'error': {'type': 'authentication_error', 'message': str(exc)},
        'error_msg': str(exc),
    }), 401


def _resolve(provider: dict, *, force_refresh: bool = False) -> oauth.ResolvedAuth:
    return oauth.resolve(provider, force_refresh=force_refresh)


def _explicit_provider() -> str:
    """Provedor escolhido por nome: header X-AI-Bridge-Provider ou ?provider=."""
    return (request.headers.get('X-AI-Bridge-Provider') or request.args.get('provider') or '').strip()


_TOOL_NAME_RE = re.compile(r'[a-zA-Z0-9_-]{1,128}\Z')


def _deepseek_safe_tools(tools, model: str):
    """Drop tool definitions DeepSeek's Responses API refuses.

    Codex ships extra tool kinds (``namespace`` bundles, ``web_search``) whose
    names contain ``::`` and whose schemas use pointers DeepSeek rejects with a
    400 ("Invalid schema for function ..."). Keeping only the tools DeepSeek
    documents (``function``, ``custom``/apply_patch, and ``web_search`` on the
    pro model) keeps the request valid; the dropped ones could never run there.
    """
    if not isinstance(tools, list):
        return tools
    safe = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        kind = tool.get('type')
        name = str(tool.get('name', ''))
        if kind == 'function' and _TOOL_NAME_RE.match(name):
            safe.append(tool)
        elif kind == 'custom' and name == 'apply_patch':
            safe.append(tool)
        elif kind == 'web_search' and str(model).startswith('deepseek-v4-pro'):
            safe.append(tool)
    return safe


def _select_target(model: str, explicit_provider: str = ''):
    """Resolve (provedor, modelo real).

    Ordem: provedor explícito (nome) > prefixo 'Provedor/modelo' > provedor do
    modelo. Com provedor explícito, o modelo pode vir sem prefixo.
    """
    model = str(model or '')
    providers = cfg.get_providers()
    if explicit_provider:
        wanted = explicit_provider.lower()
        provider = next((p for p in providers if p['name'].lower() == wanted), None)
        if provider is not None:
            prefix = provider['name'].lower() + '/'
            actual = model[len(prefix):] if model.lower().startswith(prefix) else model
            return provider, actual or model
    provider = cfg.get_provider_for_model(model)
    actual = cfg.get_model_id(model) or (model.split('/', 1)[1] if '/' in model else model)
    return provider, actual


def _post_json(provider: dict, auth: oauth.ResolvedAuth, url: str, payload: dict,
               timeout: httpx.Timeout | None = None):
    """POST JSON to upstream; on 401 refresh the OAuth token once and retry."""
    timeout = timeout or httpx.Timeout(30.0, read=300.0)
    resp = _http_post(url, json=payload, headers=auth.headers, timeout=timeout)
    if resp.status_code == 401 and oauth.is_oauth(provider):
        try:
            retried = _resolve(provider, force_refresh=True)
        except (oauth.MissingCredentials, oauth.DestinationError):
            return resp
        resp = _http_post(url, json=payload, headers=retried.headers, timeout=timeout)
    return resp


# Status que indicam problema do destino (vale tentar outro). 4xx é decisão do
# pedido/credencial: repetir em outro provedor mudaria o destino dos dados.
_TRANSIENT_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
_TRANSIENT_ERRORS = (httpx.TimeoutException, httpx.TransportError)


def _routing_policy() -> dict:
    """Política de fallback vinda da configuração (opt-in)."""
    getter = getattr(cfg, 'get_routing_policy', None)
    return getter() if callable(getter) else {}


def _fallback_candidates(provider: dict, endpoint: str, auth: oauth.ResolvedAuth):
    """Lista de (provider, auth, url) a tentar, começando pelo escolhido.

    Sem `allow_fallback` na configuração a lista tem **um** item — o
    comportamento anterior. Só entram provedores que consigam resolver
    credencial: candidato sem credencial não é tentativa válida.
    """
    from . import routing

    try:
        order = routing.resolve_order(cfg.get_providers(), explicit=[provider['name']])
    except routing.RoutingError:
        order = [provider]
    limit = routing.attempts_allowed(_routing_policy(), len(order))
    attempts = []
    for candidate in order[:limit]:
        try:
            candidate_auth = auth if candidate is provider else _resolve(candidate)
        except (oauth.MissingCredentials, oauth.DestinationError):
            continue
        attempts.append((candidate, candidate_auth,
                         candidate_auth.base_url.rstrip('/') + endpoint))
    return attempts or [(provider, auth, auth.base_url.rstrip('/') + endpoint)]


def _post_json_resilient(provider: dict, auth: oauth.ResolvedAuth, endpoint: str,
                         payload: dict, timeout: httpx.Timeout | None = None):
    """`_post_json` com fallback opt-in, apenas em falha transitória."""
    attempts = _fallback_candidates(provider, endpoint, auth)
    last = None
    for index, (candidate, candidate_auth, url) in enumerate(attempts):
        try:
            last = _post_json(candidate, candidate_auth, url, payload, timeout=timeout)
        except _TRANSIENT_ERRORS as exc:
            if index + 1 >= len(attempts):
                raise
            log.warning('upstream %s falhou (%s); tentando %s',
                        candidate.get('name'), type(exc).__name__,
                        attempts[index + 1][0].get('name'))
            continue
        if (last.status_code in _TRANSIENT_STATUS and index + 1 < len(attempts)):
            log.warning('upstream %s respondeu %s; tentando %s',
                        candidate.get('name'), last.status_code,
                        attempts[index + 1][0].get('name'))
            continue
        return last
    return last


MAX_STREAM_BYTES = 64 * 1024 * 1024


def _upstream_status_message(status: int) -> str:
    """Mensagem SSE estável; o corpo do destino nunca é devolvido ao cliente."""
    return f'destino respondeu HTTP {int(status)}'


def _log_upstream_body(status: int, body: bytes | str) -> None:
    """Registra diagnóstico redigido sem copiar o corpo para o protocolo cliente."""
    text = body.decode('utf-8', errors='replace') if isinstance(body, bytes) else str(body)
    log.warning('destino respondeu HTTP %s: %s', status, _redact_log(text[:800]))



def _sse_failure(message: str, *, status: int = 500):
    """Erro para quem pediu stream: SSE com evento terminal, nunca JSON cru."""
    def generate():
        error = {'type': 'server_error', 'message': message}
        yield 'event: error\ndata: ' + json.dumps(
            {'type': 'error', 'error': error}) + '\n\n'
        yield 'event: response.failed\ndata: ' + json.dumps({
            'type': 'response.failed',
            'response': {'id': 'resp_error', 'object': 'response',
                         'status': 'failed', 'error': error, 'output': []},
        }) + '\n\n'

    return Response(generate(), status=status, content_type='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


def _upstream_stream(url: str, payload: dict, auth: oauth.ResolvedAuth, error_event: str):
    """Pass SSE chunks through unchanged (Anthropic or Responses wire format).

    Tem teto: um upstream quebrado pode transmitir sem parar, e o `read` timeout
    não dispara enquanto chegam bytes. Acima de `MAX_STREAM_BYTES` a conexão é
    encerrada com evento de erro em vez de segurar a thread e a memória.
    """
    def generate():
        try:
            with _http_stream('POST', url, json=payload, headers=auth.headers,
                              timeout=httpx.Timeout(30.0, read=600.0)) as r:
                if r.status_code != 200:
                    body = r.read()
                    _log_upstream_body(r.status_code, body)
                    err = json.dumps({'type': 'error',
                                      'error': {'type': 'api_error',
                                                'message': _upstream_status_message(r.status_code)}})
                    yield f'event: {error_event}\ndata: {err}\n\n'
                    return
                sent = 0
                for chunk in r.iter_bytes():
                    if not chunk:
                        continue
                    sent += len(chunk)
                    if sent > MAX_STREAM_BYTES:
                        err = json.dumps({
                            'type': 'error',
                            'error': {'type': 'api_error',
                                      'message': 'resposta do destino excedeu o limite de 64 MiB'}})
                        yield f'event: {error_event}\ndata: {err}\n\n'
                        return
                    yield chunk
        except httpx.TimeoutException:
            err = json.dumps({'type': 'error',
                              'error': {'type': 'overloaded_error', 'message': 'Request timed out'}})
            yield f'event: {error_event}\ndata: {err}\n\n'
        except Exception as exc:  # noqa: BLE001 - surfaced as a sanitized SSE error
            log.warning('upstream stream interrompido: %s', _redact_log(str(exc)))
            err = json.dumps({'type': 'error',
                              'error': {'type': 'api_error',
                                        'message': 'falha ao ler o stream do destino'}})
            yield f'event: {error_event}\ndata: {err}\n\n'

    return Response(
        generate(),
        content_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no',
                 'Connection': 'keep-alive'},
    )


def _passthrough(auth: oauth.ResolvedAuth, url: str, payload: dict, stream: bool,
                 *, error_event: str = 'error', provider: dict | None = None):
    """Forward a request to an upstream that speaks the same protocol."""
    if stream:
        return _upstream_stream(url, payload, auth, error_event)
    if provider is not None:
        resp = _post_json(provider, auth, url, payload,
                          timeout=httpx.Timeout(30.0, read=600.0))
    else:
        resp = _http_post(url, json=payload, headers=auth.headers,
                          timeout=httpx.Timeout(30.0, read=600.0))
    if resp.status_code != 200:
        return _upstream_error_response(resp)
    try:
        return jsonify(resp.json())
    except ValueError:
        return jsonify({'type': 'error', 'error': {
            'type': 'api_error',
            'message': 'resposta do provedor não era JSON'}}), 502



# ─── Routes ────────────────────────────────────────────────────────────────────

@app.route('/health')
def health():
    return jsonify({'status': 'ok', 'port': _port})


def _oauth_page(message: str, ok: bool) -> str:
    import html

    safe = html.escape(message)
    color = '#16a34a' if ok else '#dc2626'
    return (
        '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
        '<title>AI Bridge — login</title></head>'
        '<body style="font-family:system-ui;background:#0b0f19;color:#e5e7eb;'
        'display:flex;align-items:center;justify-content:center;height:100vh;margin:0">'
        f'<div style="text-align:center;max-width:32rem"><h2 style="color:{color}">AI Bridge</h2>'
        f'<p>{safe}</p></div></body></html>'
    )


@app.route('/oauth/callback')
def oauth_callback():
    """Loopback redirect for the bridge's own PKCE login."""
    from . import oauth_login

    error = request.args.get('error', '')
    if error:
        return _oauth_page(f'Login cancelado: {error}', ok=False), 400
    try:
        oauth_login.complete(request.args.get('state', ''), request.args.get('code', ''))
    except Exception as exc:  # noqa: BLE001 - shown to the user in the browser
        log.warning('oauth callback failed: %s', exc)
        return _oauth_page(f'Falha no login: {exc}', ok=False), 400
    return _oauth_page('Login concluído. Pode fechar esta aba e voltar ao AI Bridge.', ok=True)




def _invalid_request(protocol: str, message: str, code: str = 'invalid_request'):
    """400 no formato de erro do protocolo do cliente.

    Antes, JSON inválido caía em `{}` e virava "Model not found" (404) com o nome
    do modelo vazio: mensagem enganosa, que manda quem depura para o lado errado.
    """
    if protocol == 'anthropic':
        return jsonify({
            'type': 'error',
            'error': {'type': 'invalid_request_error', 'message': message},
        }), 400
    return jsonify({
        'error': {'message': message, 'type': 'invalid_request_error', 'code': code},
    }), 400


def _require_object(protocol: str):
    """Devolve (data, resposta_de_erro). Só dict com `messages` (ou `input`) passa."""
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return None, _invalid_request(protocol, 'corpo da requisição deve ser um objeto JSON')
    if protocol == 'responses':
        if 'input' not in data and 'messages' not in data:
            return None, _invalid_request(protocol, 'input é obrigatório')
        return data, None
    # Presença do campo, não conteúdo: lista vazia segue para o provedor, que é quem
    # decide (a API real responde 400). O defeito era o campo AUSENTE virar 200.
    if 'messages' not in data or data['messages'] is None:
        return None, _invalid_request(protocol, 'messages é obrigatório')
    return data, None


def _estimate_anthropic_input_tokens(data: dict) -> int:
    """Estimate Anthropic input tokens without making an inference request.

    The proxy translates Anthropic Messages requests for providers that do not
    expose Anthropic's tokenizer.  Claude Desktop only needs a conservative,
    protocol-compatible count to decide when to compact a conversation, so a
    deterministic JSON-size estimate is preferable to returning 404 or
    consuming provider quota.  This is intentionally not advertised as the
    destination model's exact tokenizer count.
    """
    counted = {
        key: value for key, value in data.items()
        if key not in {'model', 'max_tokens', 'stream'}
    }
    serialized = json.dumps(counted, ensure_ascii=False, separators=(',', ':'),
                            default=str)
    return max(1, (len(serialized) + 3) // 4)


@app.route('/v1/messages/count_tokens', methods=['POST'])
def messages_count_tokens():
    """Return a local, protocol-compatible input token estimate.

    Anthropic clients call this endpoint before compaction.  Routing it to an
    OpenAI-compatible provider would be both inaccurate and needlessly costly;
    validating the configured target and counting the request locally keeps
    compaction available for every AI Bridge provider.
    """
    data, error = _require_object('anthropic')
    if error is not None:
        return error
    model = data.get('model', '')
    provider, _actual_model = _select_target(model, _explicit_provider())
    if provider is None:
        return jsonify({
            'type': 'error',
            'error': {'type': 'not_found_error',
                      'message': f'Model not found in AI Bridge: {model}'},
        }), 404
    try:
        _resolve(provider)
    except (oauth.MissingCredentials, oauth.DestinationError) as exc:
        return _auth_error(exc)
    return jsonify({'input_tokens': _estimate_anthropic_input_tokens(data)})


@app.route('/v1/messages', methods=['POST'])
def messages():
    data, error = _require_object('anthropic')
    if error is not None:
        return error
    model = data.get('model', '')

    provider, _actual_model = _select_target(model, _explicit_provider())
    if provider is None:
        return jsonify({
            'type': 'error',
            'error': {'type': 'not_found_error', 'message': f'Model not found in AI Bridge: {model}'},
        }), 404

    try:
        auth = _resolve(provider)
    except (oauth.MissingCredentials, oauth.DestinationError) as exc:
        return _auth_error(exc)

    actual_model = _actual_model
    stream = data.get('stream', False)

    # Provider speaks Anthropic natively (ex.: Claude Code OAuth): pass through.
    if auth.protocol == 'anthropic':
        url = auth.base_url.rstrip('/') + '/messages'
        return _passthrough(auth, url, {**data, 'model': actual_model}, stream, provider=provider)

    try:
        oai_req = translate.to_openai_request(data, actual_model)
    except (KeyError, TypeError, ValueError) as exc:
        return _bad_request(exc)
    headers = auth.headers
    url = auth.base_url.rstrip('/') + '/chat/completions'


    try:
        if stream:
            def generate():
                try:
                    with _http_stream(
                        'POST', url,
                        json=oai_req,
                        headers=headers,
                        timeout=httpx.Timeout(30.0, read=300.0),
                    ) as r:
                        if r.status_code != 200:
                            body = r.read()
                            _log_upstream_body(r.status_code, body)
                            err = json.dumps({
                                'type': 'error',
                                'error': {'type': 'api_error',
                                          'message': _upstream_status_message(r.status_code)},
                            })
                            yield f"event: error\ndata: {err}\n\n"
                            return
                        yield from translate.stream_to_anthropic(r.iter_lines(), model)
                except httpx.TimeoutException:
                    err = json.dumps({'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'Request timed out'}})
                    yield f"event: error\ndata: {err}\n\n"
                except httpx.ConnectError:
                    err = json.dumps({'type': 'error', 'error': {
                        'type': 'api_error',
                        'message': 'não foi possível conectar ao destino'}})
                    yield f"event: error\ndata: {err}\n\n"
                except Exception as exc:  # noqa: BLE001 - o cliente precisa de um fim
                    # Qualquer outra falha (protocolo, leitura, bug na tradução)
                    # sairia do gerador e cortaria o stream sem evento terminal:
                    # o cliente exibiria a resposta parcial como se fosse final.
                    log.warning('stream interrompido: %s', _redact_log(str(exc)))
                    err = json.dumps({'type': 'error',
                                      'error': {'type': 'api_error',
                                                'message': 'falha ao processar o stream do destino'}})
                    yield f"event: error\ndata: {err}\n\n"

            return Response(
                generate(),
                content_type='text/event-stream',
                headers={
                    'Cache-Control': 'no-cache',
                    'X-Accel-Buffering': 'no',
                    'Connection': 'keep-alive',
                },
            )

        else:
            resp = _post_json_resilient(provider, auth, '/chat/completions', oai_req)
            if resp.status_code != 200:
                return _upstream_error_response(resp)
            return jsonify(translate.to_anthropic_response(resp.json(), model))

    except httpx.TimeoutException:
        return jsonify({
            'type': 'error',
            'error': {'type': 'overloaded_error', 'message': 'Request timed out'},
        }), 529
    except httpx.ConnectError as e:
        return jsonify({
            'type': 'error',
            'error': {'type': 'api_error', 'message': f'Connection failed: {e}'},
        }), 502
    except Exception as e:
        log.exception('Unexpected proxy error')
        return jsonify({
            'type': 'error',
            'error': {'type': 'api_error', 'message': str(e)},
        }), 500



# ── R2: resultados por API autenticada (escopo `results:read`) ───────────────
# O escopo já era declarado em ROUTE_SCOPES; sem rota ele era promessa vazia.


@app.route('/v1/results', methods=['GET'])
def _results_list():
    from . import task_results

    if not task_results.enabled():
        return jsonify({'error': {
            'type': 'results_disabled',
            'message': ('armazenamento de resultados desligado; habilite com '
                        '`ai-bridge results enable` e consentimento explícito')}}), 409
    limite = request.args.get('limit', type=int) or 50
    itens = task_results.listing()[:max(1, min(limite, 200))]
    return jsonify({'ok': True, 'count': len(itens), 'results': itens})


@app.route('/v1/results/<result_id>', methods=['GET'])
def _results_read(result_id: str):
    from . import task_results

    if not task_results.enabled():
        return jsonify({'error': {'type': 'results_disabled',
                                  'message': 'armazenamento de resultados desligado'}}), 409
    try:
        return jsonify(task_results.read(result_id))
    except task_results.NotFound:
        return jsonify({'error': {'type': 'not_found',
                                  'message': f'resultado não encontrado: {result_id}'}}), 404
    except task_results.ResultsError as exc:
        return jsonify({'error': {'type': exc.reason, 'message': str(exc)}}), 409


@app.route('/v1/models')
def models():
    """List all configured models in OpenAI format."""
    data = []
    for p in cfg.get_providers():
        for m in p.get('models', []):
            label = m.get('label', m['id'])
            data.append({
                'id': f"{p['name']}/{m['id']}",
                'object': 'model',
                'created': 0,
                'owned_by': p['name'],
                'display_name': f"{label} · {p['name']}",
            })
    return jsonify({'object': 'list', 'data': data})


@app.route('/v1/codex-models')
def codex_models():
    """Return non-secret Codex model metadata for the loopback-only model picker.

    Codex may fetch model_catalog_url without forwarding provider authorization.
    The route exposes only configured model IDs/labels, never provider credentials.
    """
    catalog = []
    for provider in cfg.get_providers():
        for model in provider.get('models', []):
            model_id = f"{provider['name']}/{model['id']}"
            label = model.get('label', model['id'])
            catalog.append({
                'slug': model_id,
                # Match Codex Desktop's local model_catalog_json schema.
                'displayName': f"{label} · {provider['name']}",
                'display_name': f"{label} · {provider['name']}",
                'provider': 'ai_bridge',
                'hidden': False,
                'description': f"{label} via AI Bridge ({provider['name']}).",
                'default_reasoning_level': 'medium',
                'supported_reasoning_levels': [
                    {'effort': 'low', 'description': 'Respostas mais rápidas.'},
                    {'effort': 'medium', 'description': 'Equilíbrio entre velocidade e profundidade.'},
                    {'effort': 'high', 'description': 'Maior profundidade para tarefas complexas.'},
                ],
                'shell_type': 'shell_command',
                'visibility': 'list',
                'supported_in_api': True,
                'priority': len(catalog) + 1,
                'additional_speed_tiers': [],
                'service_tiers': [],
                'default_service_tier': None,
                'availability_nux': None,
                'upgrade': None,
                'support_verbosity': False,
                'default_verbosity': None,
                'apply_patch_tool_type': 'freeform',
                'web_search_tool_type': 'text',
                'truncation_policy': {'mode': 'tokens', 'limit': 10000},
                'effective_context_window_percent': 95,
                'experimental_supported_tools': [],
                'input_modalities': ['text'],
                'base_instructions': 'Modelo externo conectado pelo AI Bridge. Siga as instruções do usuário.',
            })
    return jsonify({'models': catalog})


@app.route('/v1/responses', methods=['POST'])
def responses():
    """Responses API adapter used by Codex; upstream remains OpenAI Chat Completions."""
    from . import responses_api

    data, error = _require_object('responses')
    if error is not None:
        return error
    model = str(data.get('model', ''))
    provider, _actual_model = _select_target(model, _explicit_provider())
    if provider is None:
        return jsonify({
            'error': {'message': f'Model not found in AI Bridge: {model}', 'type': 'invalid_request_error'}
        }), 404
    actual_model = cfg.get_model_id(model) or model

    try:
        auth = _resolve(provider)
    except (oauth.MissingCredentials, oauth.DestinationError) as exc:
        return _auth_error(exc)

    # Provider speaks the Responses API natively (Codex/ChatGPT OAuth, DeepSeek):
    # forward the request untouched so tools, reasoning items and streaming match.
    if auth.protocol == 'responses':
        url = auth.base_url.rstrip('/') + '/responses'
        payload = {**data, 'model': actual_model}
        if 'deepseek.com' in auth.base_url.lower() and 'tools' in payload:
            payload['tools'] = _deepseek_safe_tools(payload.get('tools'), actual_model)
        # O backend do ChatGPT (Codex OAuth) recusa a requisição sem "store": false
        # explícito; outros provedores Responses decidem por conta própria.
        if (auth.source == 'codex' or 'chatgpt.com' in auth.base_url) and 'store' not in payload:
            payload['store'] = False
        return _passthrough(auth, url, payload,
                            bool(data.get('stream')), provider=provider)

    try:
        chat_request = responses_api.to_chat_request(
            data, actual_model, supports_reasoning=bool(provider.get('supports_reasoning')))
    except ValueError as exc:
        return jsonify({'error': {'message': str(exc), 'type': 'invalid_request_error'}}), 400

    url = auth.base_url.rstrip('/') + '/chat/completions'
    try:
        if data.get('stream'):
            response_id = responses_api.new_response_id()
            stream_context = _http_stream(
                'POST', url, json={**chat_request, 'stream': True},
                headers=auth.headers, timeout=httpx.Timeout(30.0, read=300.0))
            upstream = stream_context.__enter__()
            if upstream.status_code != 200:
                body = upstream.read()
                stream_context.__exit__(None, None, None)
                if isinstance(body, bytes):
                    body = body.decode('utf-8', errors='replace')
                return _sse_failure(body[:500], status=upstream.status_code)

            def generate_responses_stream():
                try:
                    yield from responses_api.stream_from_chat(
                        upstream.iter_lines(), model, response_id=response_id)
                except Exception as exc:  # noqa: BLE001 - preserve terminal SSE on interruption
                    log.warning('Responses stream interrompido: %s', _redact_log(str(exc)))
                    yield responses_api.stream_failure(
                        model, 'upstream stream interrupted', response_id)
                finally:
                    stream_context.__exit__(None, None, None)

            return Response(
                generate_responses_stream(), content_type='text/event-stream',
                headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
            )

        resp = _post_json_resilient(provider, auth, '/chat/completions', chat_request)
        if resp.status_code != 200:
            if data.get('stream'):
                return _sse_failure(resp.text[:500], status=resp.status_code)
            return _upstream_error_response(resp)
        try:
            upstream_json = resp.json()
        except ValueError:
            # 200 com HTML (portal de captura, proxy corporativo) não é resposta.
            if data.get('stream'):
                return _sse_failure('destino respondeu 200 sem JSON', status=502)
            return jsonify({'error': {'type': 'upstream_error',
                                      'message': 'destino respondeu 200 sem JSON'}}), 502
        response_data = responses_api.from_chat_response(upstream_json, model)
        return jsonify(response_data)
    except httpx.TimeoutException:
        if data.get('stream'):
            return _sse_failure('Request timed out', status=529)
        return jsonify({'error': {'message': 'Request timed out', 'type': 'server_error'}}), 529
    except httpx.ConnectError:
        if data.get('stream'):
            return _sse_failure('Connection failed to provider', status=502)
        return jsonify({'error': {'message': 'Connection failed to provider', 'type': 'server_error'}}), 502
    except Exception as exc:
        log.exception('Unexpected error (Responses API)')
        return jsonify({'error': {'message': str(exc), 'type': 'server_error'}}), 500


@app.route('/v1/chat/completions', methods=['POST'])
def chat_completions():
    """OpenAI-compatible endpoint — for Codex, Cursor and other OpenAI clients."""
    data, error = _require_object('openai')
    if error is not None:
        return error
    model = data.get('model', '')

    provider, _actual_model = _select_target(model, _explicit_provider())
    if provider is None:
        return jsonify({
            'error': {
                'message': f'Model not found in AI Bridge: {model}',
                'type': 'invalid_request_error',
                'code': 'model_not_found',
            }
        }), 404

    actual_model = _actual_model
    req = {**data, 'model': actual_model}

    try:
        auth = _resolve(provider)
    except (oauth.MissingCredentials, oauth.DestinationError) as exc:
        return _auth_error(exc)

    if auth.protocol == 'responses':
        return jsonify({'error': {
            'message': 'Este provedor fala Responses API; use /v1/responses.',
            'type': 'invalid_request_error',
        }}), 501
    if auth.protocol == 'anthropic':
        # Anthropic não expõe /chat/completions: mandar para lá geraria um 404 do
        # destino, confuso para quem chamou. Recusar aqui diz o que fazer.
        return jsonify({'error': {
            'message': 'Este provedor fala Anthropic Messages; use /v1/messages.',
            'type': 'invalid_request_error',
        }}), 501

    headers = auth.headers
    url = auth.base_url.rstrip('/') + '/chat/completions'
    stream = data.get('stream', False)


    try:
        if stream:
            def gen_oai():
                try:
                    with _http_stream(
                        'POST', url, json=req, headers=headers,
                        timeout=httpx.Timeout(30.0, read=300.0),
                    ) as r:
                        if r.status_code != 200:
                            body = r.read()
                            _log_upstream_body(r.status_code, body)
                            failure = {'error': {
                                'type': 'api_error',
                                'message': _upstream_status_message(r.status_code)}}
                            yield f"data: {json.dumps(failure)}\n\n"
                            yield 'data: [DONE]\n\n'
                            return
                        saw_done = False
                        saw_finish = False
                        for line in r.iter_lines():
                            if not line:
                                continue
                            stripped = line.strip()
                            if stripped == 'data: [DONE]':
                                saw_done = True
                            elif stripped.startswith('data: '):
                                try:
                                    payload = json.loads(stripped[6:])
                                except ValueError:
                                    payload = {}
                                for choice in (payload.get('choices') or []):
                                    if isinstance(choice, dict) and choice.get('finish_reason'):
                                        saw_finish = True
                            yield line + '\n\n'
                        if not saw_done:
                            if not saw_finish:
                                # Stream cortado sem sinal de término: avisar antes
                                # do [DONE], senão o cliente trata o parcial como final.
                                yield 'data: ' + json.dumps({'error': {
                                    'type': 'api_error',
                                    'message': 'o stream do destino terminou sem finish_reason'}}) + '\n\n'
                            # Sem [DONE] o cliente OpenAI fica esperando para sempre.
                            yield 'data: [DONE]\n\n'
                except Exception as exc:
                    log.warning('chat stream interrompido: %s', _redact_log(str(exc)))
                    failure = {'error': {
                        'type': 'api_error',
                        'message': 'falha ao processar o stream do destino'}}
                    yield f"data: {json.dumps(failure)}\n\n"
                    yield 'data: [DONE]\n\n'

            return Response(
                gen_oai(),
                content_type='text/event-stream',
                headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
            )

        resp = _post_json_resilient(provider, auth, '/chat/completions', req)
        if resp.status_code != 200:
            return _upstream_error_response(resp)
        return jsonify(resp.json())

    except httpx.TimeoutException:
        return jsonify({'error': {'message': 'Request timed out', 'type': 'server_error'}}), 529
    except httpx.ConnectError as e:
        return jsonify({'error': {'message': f'Connection failed: {e}', 'type': 'server_error'}}), 502
    except Exception as e:
        log.exception('Unexpected proxy error (chat/completions)')
        return jsonify({'error': {'message': str(e), 'type': 'server_error'}}), 500


# ─── Server lifecycle ───────────────────────────────────────────────────────────

def _find_port(preferred: int) -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(('127.0.0.1', preferred))
        s.close()
        return preferred
    except OSError:
        s.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start() -> int:
    global _thread, _port
    if _thread and _thread.is_alive():
        return _port  # type: ignore[return-value]

    preferred = cfg.get_port()
    _port = _find_port(preferred)
    # Instalação nova: cria o primeiro token e grava o segredo em arquivo 0600
    # (nunca no log). Sem token, o proxy não atende — não há bypass.
    try:
        criado = proxy_auth.ensure_bootstrap()
        if criado:
            log.warning('token de acesso criado (%r); segredo em %s',
                        criado['token']['name'],
                        proxy_auth.tokens_file().parent / 'proxy-token.txt')
    except Exception as exc:      # noqa: BLE001 - não impede o proxy de subir
        log.warning('não foi possível preparar o token de acesso: %s', exc)

    def run():
        wz_log = logging.getLogger('werkzeug')
        wz_log.setLevel(logging.ERROR)
        app.run(host='127.0.0.1', port=_port, threaded=True, use_reloader=False)

    _thread = threading.Thread(target=run, daemon=True, name='ai-bridge-proxy')
    _thread.start()
    return _port  # type: ignore[return-value]


def get_port() -> int | None:
    return _port


def is_running() -> bool:
    return _thread is not None and _thread.is_alive()
