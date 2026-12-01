"""R2 — ponte entre a UI e o cofre de resultados."""
import json

import pytest

from ai_bridge import bridge, task_results as tr


@pytest.fixture
def ponte(monkeypatch, tmp_path):
    monkeypatch.setenv('AI_BRIDGE_RESULTS_DB', str(tmp_path / 'results.db'))
    monkeypatch.setenv('AI_BRIDGE_RESULTS_KEY', str(tmp_path / 'results.key'))
    from ai_bridge import config

    arquivo = config._config_file()
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps({'providers': [], 'settings': {'results': {
        'enabled': True, 'retention_days': 3,
        'max_bytes': 8192, 'max_item_bytes': 2048}}}), encoding='utf-8')
    return bridge.Bridge()


def test_bridge_results_flow(ponte):
    assert ponte.results_status()['enabled'] is True
    registro = tr.save('job-1', 'codex', 'saida da ponte', consent=True)

    lista = ponte.results_list()
    assert lista['ok'] is True and lista['count'] == 1
    assert 'content' not in json.dumps(lista['items'])

    lido = ponte.results_read(registro['id'])
    assert lido['ok'] is True and lido['content'] == 'saida da ponte'

    exportado = ponte.results_export(registro['id'])
    assert exportado['ok'] is True
    assert exportado['export']['content'] == 'saida da ponte'

    assert ponte.results_delete(registro['id'])['deleted'] == 1
    assert ponte.results_read(registro['id'])['ok'] is False


def test_bridge_reports_missing_result(ponte):
    assert ponte.results_read('nao-existe')['ok'] is False
    assert ponte.results_export('nao-existe')['ok'] is False
    assert ponte.results_delete('')['ok'] is False


def test_bridge_toggles_storage(ponte):
    assert ponte.results_set_enabled(False)['enabled'] is False
    with pytest.raises(tr.ConsentRequired):
        tr.save('job', 'codex', 'x', consent=True)
    assert ponte.results_set_enabled(True)['enabled'] is True


def test_bridge_delete_batch_requires_scope(ponte):
    tr.save('job', 'codex', 'x', consent=True)
    assert ponte.results_delete()['ok'] is False
    assert ponte.results_delete(everything=True)['deleted'] == 1
