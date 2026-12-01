"""R2 — CLI de resultados: fluxo completo e códigos de saída."""
import json

import pytest

from ai_bridge import cli, task_results as tr


@pytest.fixture
def ambiente(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('AI_BRIDGE_RESULTS_DB', str(tmp_path / 'results.db'))
    monkeypatch.setenv('AI_BRIDGE_RESULTS_KEY', str(tmp_path / 'results.key'))
    from ai_bridge import config

    arquivo = config._config_file()
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    arquivo.write_text(json.dumps({'providers': [], 'settings': {'results': {
        'enabled': True, 'retention_days': 5,
        'max_bytes': 8192, 'max_item_bytes': 4096}}}), encoding='utf-8')
    return capsys


def test_status_reports_settings_without_content(ambiente):
    tr.save('job-1', 'codex', 'primeiro', consent=True)
    assert cli.main(['results', 'status', '--json']) == cli.EXIT_OK
    payload = json.loads(ambiente.readouterr().out)
    assert payload['enabled'] is True
    assert payload['settings']['retention_days'] == 5
    assert payload['counts']['total'] == 1
    assert 'primeiro' not in json.dumps(payload)


def test_show_list_and_export(ambiente, tmp_path):
    registro = tr.save('job-1', 'codex', 'conteudo do job', consent=True)

    assert cli.main(['results', 'list', '--json']) == cli.EXIT_OK
    lista = json.loads(ambiente.readouterr().out)
    assert lista['count'] == 1
    assert lista['items'][0]['id'] == registro['id']

    assert cli.main(['results', 'show', registro['id']]) == cli.EXIT_OK
    assert 'conteudo do job' in ambiente.readouterr().out

    destino = tmp_path / 'export.json'
    assert cli.main(['results', 'export', registro['id'], '--out', str(destino)]) == cli.EXIT_OK
    dados = json.loads(destino.read_text(encoding='utf-8'))
    assert dados['content'] == 'conteudo do job'
    assert dados['schema'] == tr.SCHEMA


def test_unknown_id_exits_three(ambiente):
    assert cli.main(['results', 'show', 'nao-existe']) == cli.EXIT_NOT_FOUND
    assert cli.main(['results', 'export', 'nao-existe']) == cli.EXIT_NOT_FOUND


def test_delete_requires_a_scope(ambiente):
    tr.save('job-1', 'codex', 'x', consent=True)
    assert cli.main(['results', 'delete']) == cli.EXIT_USAGE
    assert cli.main(['results', 'delete', '--all']) == cli.EXIT_OK
    assert tr.listing() == []


def test_enable_and_disable_through_cli(ambiente):
    assert cli.main(['results', 'enable', '--off']) == cli.EXIT_OK
    assert tr.enabled() is False
    with pytest.raises(tr.ConsentRequired):
        tr.save('job', 'codex', 'x', consent=True)
    assert cli.main(['results', 'enable', '--on']) == cli.EXIT_OK
    assert tr.enabled() is True


def test_doctor_quiet_prints_nothing_and_keeps_exit_code(ambiente, capsys):
    """Hook do plugin chama `doctor --quiet`; se a flag não existir, o hook nunca roda."""
    assert cli.main(['doctor', '--quiet']) == cli.EXIT_OK
    assert capsys.readouterr().out == ''


def test_doctor_quiet_flag_is_documented():
    import subprocess
    import sys

    saida = subprocess.run([sys.executable, '-m', 'ai_bridge.cli', 'doctor', '--help'],
                           capture_output=True, text=True, timeout=120)
    assert '--quiet' in (saida.stdout + saida.stderr)


def test_jobs_resume_requires_the_job_and_a_prompt(ambiente, capsys):
    """`rescue` aponta para cá: sem prompt não há como reenviar (nada é persistido)."""
    from ai_bridge import cli

    assert cli.main(['jobs', 'resume', 'nao-existe', '--prompt', 'contexto']) == cli.EXIT_NOT_FOUND
    saida = capsys.readouterr().out
    assert 'não encontrado' in saida
