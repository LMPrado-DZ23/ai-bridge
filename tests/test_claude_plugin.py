"""R3 — plugin opcional do Claude Code: geração, instalação e review gate."""
import json

import pytest

from ai_bridge import claude_plugin as cp


@pytest.fixture
def destino(tmp_path):
    return tmp_path / 'ai-bridge'


def test_build_writes_official_structure(destino):
    resultado = cp.build(destino)
    assert resultado['ok'] is True
    assert resultado['count'] == len(cp.COMMANDS) == 11

    manifesto = json.loads((destino / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
    assert manifesto['name'] == 'ai-bridge'
    assert manifesto['commands'] == './commands'
    assert manifesto['license'] == 'MIT'
    assert manifesto['version']

    comandos = sorted(item.name for item in (destino / 'commands').glob('*.md'))
    assert comandos == sorted(f'{nome}.md' for nome in cp.COMMANDS)
    for arquivo in (destino / 'commands').glob('*.md'):
        texto = arquivo.read_text(encoding='utf-8')
        assert texto.startswith('---')
        assert 'description:' in texto
        assert 'ai-bridge ' in texto


def test_commands_do_not_reimplement_orchestration(destino):
    """Cada comando delega ao núcleo (CLI); nenhum carrega lógica de orquestração."""
    cp.build(destino)
    for arquivo in (destino / 'commands').glob('*.md'):
        texto = arquivo.read_text(encoding='utf-8').lower()
        assert 'ai-bridge ' in texto
        for proibido in ('consensus.py', 'supervisor', 'subprocess', 'requests.post'):
            assert proibido not in texto


def test_mcp_config_uses_the_embedded_server(destino):
    cp.build(destino)
    dados = json.loads((destino / '.mcp.json').read_text(encoding='utf-8'))
    assert dados['mcpServers']['ai-bridge'] == {'command': 'ai-bridge',
                                                'args': ['mcp', 'serve']}


def test_hooks_are_opt_in(destino):
    cp.build(destino)
    assert not (destino / 'hooks' / 'hooks.json').exists()

    cp.build(destino, hooks=True)
    hooks = json.loads((destino / 'hooks' / 'hooks.json').read_text(encoding='utf-8'))
    assert 'SessionStart' in hooks['hooks']
    assert 'Stop' in hooks['hooks']
    assert 'ai-bridge gate check' in json.dumps(hooks)


def test_install_refuses_to_overwrite_unknown_directory(destino):
    destino.mkdir(parents=True)
    (destino / 'alheio.txt').write_text('nao e nosso', encoding='utf-8')

    resultado = cp.install(destino)
    assert resultado['ok'] is False
    assert 'não é um plugin' in resultado['error']

    assert cp.install(destino, force=True)['ok'] is True
    assert (destino / 'alheio.txt').exists()   # build não apagou o que não é seu


def test_install_and_uninstall_are_idempotent(destino):
    instalado = cp.install(destino)
    assert instalado['installed'] is True
    assert cp.install(destino)['ok'] is True          # reinstala por cima do nosso

    removido = cp.uninstall(destino)
    assert removido == {'ok': True, 'removed': True, 'path': str(destino)}
    assert not destino.exists()

    assert cp.uninstall(destino)['removed'] is False  # nada a remover


def test_uninstall_refuses_foreign_plugin(destino):
    destino.mkdir(parents=True)
    (destino / '.claude-plugin').mkdir()
    (destino / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'outro'}), encoding='utf-8')
    resultado = cp.uninstall(destino)
    assert resultado['ok'] is False
    assert destino.exists()


def test_gate_stops_on_each_limit():
    conf = {'max_iterations': 2, 'timeout_seconds': 5, 'budget_tokens': 100}

    assert cp.gate_check(1, 1, 10, 2, conf)['decision'] == 'continue'
    assert cp.gate_check(3, 1, 10, 2, conf)['stop_reason'] == 'max_iterations'
    assert cp.gate_check(1, 6, 10, 2, conf)['stop_reason'] == 'timeout'
    assert cp.gate_check(1, 1, 101, 2, conf)['stop_reason'] == 'budget'
    assert cp.gate_check(1, 1, 10, 0, conf)['stop_reason'] == 'clean'


def test_gate_is_always_interruptible_and_reports_observed():
    resultado = cp.gate_check(0, 0.5, 0, 1, {'max_iterations': 1, 'timeout_seconds': 10,
                                             'budget_tokens': 0})
    assert resultado['interruptible'] is True
    assert resultado['observed']['findings'] == 1
    assert resultado['limits']['max_iterations'] == 1
    assert resultado['schema'] == cp.GATE_SCHEMA


def test_gate_config_reads_limits_from_file(tmp_path, monkeypatch):
    arquivo = tmp_path / 'gate.json'
    arquivo.write_text(json.dumps({'max_iterations': 1, 'timeout_seconds': 3,
                                   'budget_tokens': 50}), encoding='utf-8')
    conf = cp.gate_config(arquivo)
    assert conf == {'max_iterations': 1, 'timeout_seconds': 3, 'budget_tokens': 50}


def test_frontmatter_is_valid_yaml_even_with_colons(destino):
    """Descrição com ':' quebrava o parser do host e o comando carregava vazio."""
    import yaml

    cp.build(destino)
    for arquivo in (destino / 'commands').glob('*.md'):
        texto = arquivo.read_text(encoding='utf-8')
        assert texto.startswith('---\n')
        front = texto.split('---\n')[1]
        dados = yaml.safe_load(front)
        assert isinstance(dados, dict), arquivo.name
        assert dados['description'], arquivo.name
        assert dados['allowed-tools'] == 'Bash'


def test_descriptions_with_colon_are_quoted(destino):
    cp.build(destino)
    doutor = (destino / 'commands' / 'doctor.md').read_text(encoding='utf-8')
    assert "Saúde do AI Bridge:" in doutor
    assert "description: '" in doutor or 'description: "' in doutor


def test_build_writes_a_square_png_icon(destino):
    resultado = cp.build(destino)
    assert resultado['icon']['ok'] is True
    icone = destino / '.claude-plugin' / 'icon.png'
    assert icone.is_file()
    with icone.open('rb') as handle:
        assert handle.read(8) == b'\x89PNG\r\n\x1a\n'
    assert icone.stat().st_size < 2 * 1024 * 1024


def test_host_validation_reports_not_run_without_the_binary(destino, monkeypatch):
    cp.build(destino)
    monkeypatch.setattr('shutil.which', lambda nome: None)
    resultado = cp.validate(destino)
    assert resultado['state'] == 'NOT_RUN'
    assert 'PATH' in resultado['reason']


def test_host_validation_maps_exit_codes(destino, monkeypatch):
    cp.build(destino)

    class Proc:
        def __init__(self, code, texto):
            self.returncode = code
            self.stdout = texto
            self.stderr = ''

    monkeypatch.setattr('shutil.which', lambda nome: 'claude')
    monkeypatch.setattr('subprocess.run', lambda *a, **k: Proc(0, 'Validation passed'))
    assert cp.validate(destino)['state'] == 'PASS'

    monkeypatch.setattr('subprocess.run',
                        lambda *a, **k: Proc(1, 'Found 1 error:\n\n> frontmatter: quebrado\n'))
    falhou = cp.validate(destino)
    assert falhou['state'] == 'FAIL'
    assert any('frontmatter' in erro for erro in falhou['errors'])
    assert falhou['errors'][0].startswith('Found 1 error')


def test_every_plugin_command_resolves_in_the_cli():
    """O comando do plugin aponta para um verbo que existe de verdade.

    Foi assim que `jobs submit` (usado pelo `delegate`) apareceu como quebrado: o wrapper
    referenciava um subcomando que a CLI não tinha.
    """
    import subprocess
    import sys

    from ai_bridge import claude_plugin as cp

    for nome, spec in cp.COMMANDS.items():
        partes = [parte for parte in spec['cli'].split() if not parte.startswith('{')]
        # deixa só o caminho de subcomandos: para no primeiro token que é valor de opção
        caminho = []
        for parte in partes:
            if parte.startswith('-'):
                break
            caminho.append(parte)
        proc = subprocess.run([sys.executable, '-m', 'ai_bridge.cli', *caminho, '--help'],
                              capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, f"{nome}: ai-bridge {' '.join(caminho)} --help falhou: " \
                                     f"{(proc.stdout + proc.stderr)[-200:]}"


def test_jobs_submit_requires_policy(monkeypatch, tmp_path, capsys):
    """`delegate` não pode rodar sem política; e nunca aprova sozinho."""
    from ai_bridge import cli

    monkeypatch.setenv('AI_BRIDGE_POLICY_FILE', str(tmp_path / 'policy.json'))
    codigo = cli.main(['jobs', 'submit', '--agent', 'codex', '--prompt', 'oi'])
    assert codigo == cli.EXIT_BLOCKED
    saida = capsys.readouterr().out
    assert 'bloqueado' in saida or 'política' in saida


def test_uninstall_preserves_files_the_user_added(destino):
    """`rmtree` apagaria o comando que o usuário criou; a remoção é cirúrgica."""
    cp.install(destino)
    meu = destino / 'commands' / 'meu-review.md'
    meu.write_text('---\ndescription: meu\n---\n', encoding='utf-8')

    resultado = cp.uninstall(destino)
    assert resultado['ok'] is True
    assert meu.exists()                                  # o arquivo do usuário fica
    assert 'meu-review.md' in ' '.join(resultado['preserved_files'])
    assert not (destino / 'commands' / 'review.md').exists()   # o nosso sai
    assert not (destino / '.claude-plugin').exists()
