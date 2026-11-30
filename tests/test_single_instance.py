"""Instância única: abrir de novo reaproveita a que já está rodando."""
import json
import os
import stat

from ai_bridge import single_instance
from ai_bridge.browser_mode import BrowserHost


class _Bridge:
    def state(self):
        return {'ok': True}


def _state(tmp_path):
    return tmp_path / 'runtime.json'


def test_no_file_means_no_adoption(tmp_path):
    assert single_instance.adopt_existing(_state(tmp_path)) is None


def test_written_state_is_private_and_roundtrips(tmp_path):
    path = _state(tmp_path)
    single_instance.write_state(port=12345, token='tok', path=path)
    data = single_instance.read_state(path)
    assert data['port'] == 12345 and data['token'] == 'tok'
    assert data['pid'] == os.getpid()
    mode = stat.S_IMODE(path.stat().st_mode)
    if os.name == 'posix':
        assert mode == 0o600


def test_dead_pid_is_not_adopted(tmp_path):
    path = _state(tmp_path)
    single_instance.write_state(port=1, token='tok', path=path)
    data = single_instance.read_state(path)
    data['pid'] = 999999
    path.write_text(json.dumps(data), encoding='utf-8')
    assert single_instance.adopt_existing(path) is None


def test_corrupt_state_is_ignored(tmp_path):
    path = _state(tmp_path)
    path.write_text('{isso nao e json', encoding='utf-8')
    assert single_instance.read_state(path) is None
    assert single_instance.adopt_existing(path) is None


def test_live_instance_is_adopted_by_url(tmp_path):
    path = _state(tmp_path)
    host = BrowserHost(_Bridge())
    host.start()
    try:
        single_instance.write_state(port=host.port, token=host.token, path=path)
        adopted = single_instance.adopt_existing(path)
        assert adopted == single_instance.url_of(single_instance.read_state(path))
        assert f':{host.port}/?t={host.token}' in adopted
    finally:
        host.stop()


def test_clear_only_removes_own_state(tmp_path):
    path = _state(tmp_path)
    single_instance.write_state(port=1, token='a', path=path)
    assert path.is_file()
    single_instance.clear_state(path)
    assert not path.exists()

    # Estado de outro processo não pode ser apagado por engano.
    path.write_text(json.dumps({'pid': 999999, 'port': 1, 'token': 'b'}),
                    encoding='utf-8')
    single_instance.clear_state(path)
    assert path.is_file()
