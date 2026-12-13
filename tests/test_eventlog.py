"""Log de eventos: rotação, saneamento e integração com o proxy."""
from pathlib import Path

from ai_bridge import eventlog, proxy


def _setup(tmp_path, monkeypatch, max_bytes=400):
    monkeypatch.setenv(eventlog.EVENTLOG_DIR_ENV, str(tmp_path / 'logs'))
    monkeypatch.setattr(eventlog, 'MAX_BYTES', max_bytes)
    eventlog.clear()


def test_append_and_read_recent(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    eventlog.append({'path': '/v1/models', 'method': 'GET', 'status': 200, 'ms': 3.2,
                     'provider': 'DeepSeek', 'model': 'DeepSeek/x'})
    events = eventlog.read_recent()
    assert len(events) == 1
    assert events[0]['path'] == '/v1/models'
    assert events[0]['ts']


def test_extra_fields_are_dropped(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    eventlog.append({'path': '/x', 'prompt': 'segredo', 'authorization': 'Bearer abc'})
    raw = (tmp_path / 'logs' / 'events.jsonl').read_text(encoding='utf-8')
    assert 'segredo' not in raw
    assert 'Bearer' not in raw


def test_rotation_keeps_bounded_files(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, max_bytes=120)
    for i in range(30):
        eventlog.append({'path': f'/p{i}', 'method': 'GET', 'status': 200, 'ms': 1})
    files = sorted(p.name for p in (tmp_path / 'logs').iterdir())
    assert 'events.jsonl' in files
    assert len(files) <= eventlog.KEEP_FILES
    recent = eventlog.read_recent(5)
    assert 1 <= len(recent) <= eventlog.KEEP_FILES


def test_read_recent_on_missing_dir_returns_empty(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    assert eventlog.read_recent() == []


def test_proxy_writes_event_log(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    proxy.reset_metrics()
    client = proxy.app.test_client()
    client.post('/v1/chat/completions', json={'model': 'DeepSeek/z', 'messages': []})
    events = eventlog.read_recent()
    assert events and events[0]['path'] == '/v1/chat/completions'
    assert events[0]['provider'] == 'DeepSeek'
    assert 'prompt' not in events[0]


def test_logs_screen_is_wired():
    root = Path(__file__).resolve().parents[1]
    html = (root / 'ai_bridge' / 'ui' / 'index.html').read_text(encoding='utf-8')
    js = (root / 'ai_bridge' / 'ui' / 'app.js').read_text(encoding='utf-8')
    assert 'data-screen="logs"' in html
    assert 'id="btn-logs"' in html
    assert 'id="logs-list"' in html
    assert 'renderLogs' in js and "api('get_logs'" in js


def test_write_failure_is_reported_not_silent(tmp_path, monkeypatch):
    """Log não gravável não pode deixar a tela vazia sem explicação."""
    from ai_bridge import eventlog

    monkeypatch.setattr(eventlog, '_LAST_ERROR', {})

    def explode(*a, **k):
        raise PermissionError('acesso negado')

    monkeypatch.setattr(eventlog.Path, 'mkdir', explode)
    eventlog.append({'method': 'GET', 'path': '/x', 'status': 200, 'ms': 1})

    state = eventlog.status()
    assert state['writable'] is False
    assert 'PermissionError' in state['error']


def test_bridge_exposes_the_write_error(tmp_path, monkeypatch):
    from ai_bridge import bridge, eventlog

    monkeypatch.setattr(eventlog, 'read_recent', lambda limit=200: [])
    monkeypatch.setattr(eventlog, 'status',
                        lambda: {'dir': 'D', 'writable': False, 'error': 'PermissionError: x'})
    res = bridge.Bridge().get_logs(10)
    assert res['writable'] is False
    assert 'PermissionError' in res['write_error']


def test_status_probes_writability_before_any_failure(tmp_path, monkeypatch):
    """Sem requisição ainda, a tela já tem de saber que o diretório não é gravável."""
    from ai_bridge import eventlog

    monkeypatch.setattr(eventlog, '_LAST_ERROR', {})
    monkeypatch.setattr(eventlog, '_PROBE', {'at': 0.0, 'error': ''})

    def negado(*a, **k):
        raise PermissionError('acesso negado')

    monkeypatch.setattr(eventlog.Path, 'mkdir', negado)

    estado = eventlog.status()
    assert estado['writable'] is False
    assert 'PermissionError' in estado['error']
