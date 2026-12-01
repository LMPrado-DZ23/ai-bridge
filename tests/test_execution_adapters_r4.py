"""R4 fatia 2 — adaptadores governados provados pelo help.

Cada adaptador só vale quando o `--help` da versão instalada mostra a flag exigida.
O teste usa `plan_run` com observações explícitas: não chama binário nenhum.
"""
import pytest

from ai_bridge.adapters import execution

NOVOS = ('copilot', 'opencode', 'qwen', 'kimi')


@pytest.fixture
def pedido(tmp_path):
    def _montar(agent, prompt='resuma o diff', workspace=None):
        destino = str(workspace or tmp_path)
        return execution.prepare_request(agent, prompt, destino, mode='delegate',
                                         allowed_roots=[destino])
    return _montar


def _observado(flags):
    return {flag: True for flag in flags}


def test_new_adapters_are_registered():
    for agente in NOVOS:
        assert 'delegate' in execution.supported_modes(agente), agente


def test_each_new_adapter_plans_argv_from_observed_flag(pedido):
    casos = {
        'copilot': ['-p', 'resuma o diff'],
        'opencode': ['run', 'resuma o diff'],
        'qwen': ['-p', 'resuma o diff'],
        'kimi': ['-p', 'resuma o diff'],
    }
    for agente, esperado in casos.items():
        spec = execution.ADAPTERS[agente]['delegate']
        observado = _observado(spec['required'])
        plano = execution.plan_run(pedido(agente), _launch(agente), observado)
        argv = list(plano.argv)
        assert argv[-len(esperado):] == esperado, (agente, argv)
        assert plano.stdin_prompt is False


def _launch(agent):
    """Plano de lançamento a partir do comando declarado em agents.COMMANDS."""
    from ai_bridge import agents

    comando = list(agents.COMMANDS[agent])
    return execution.LaunchPlan(executable=comando[0], extra_args=tuple(comando[1:]))


def test_adapter_refuses_when_flag_is_not_observed(pedido):
    for agente in NOVOS:
        spec = execution.ADAPTERS[agente]['delegate']
        sem_flag = {flag: False for flag in spec['required']}
        with pytest.raises(execution.Unsupported, match='não verificadas'):
            execution.plan_run(pedido(agente), _launch(agente), sem_flag)


def test_required_flags_are_declared_in_the_specs(pedido):
    """Se a flag não está declarada no SPEC, o modo nunca pode ficar disponível."""
    from ai_bridge import agent_registry

    for agente, modos in execution.ADAPTERS.items():
        spec = next((item for item in agent_registry.SPECS if item.id == agente), None)
        assert spec is not None, f'{agente} tem adaptador mas não está nos SPECS'
        for modo, regras in modos.items():
            faltando = [flag for flag in regras['required']
                        if flag not in spec.capability_flags]
            assert not faltando, f'{agente}.{modo}: flags fora do SPEC: {faltando}'


def test_launch_commands_exist_for_every_adapter():
    from ai_bridge import agents

    for agente in execution.ADAPTERS:
        assert agente in agents.COMMANDS, f'{agente} tem adaptador mas não tem lançamento'


def test_prompt_starting_with_dash_is_refused_when_going_in_argv(pedido):
    plano_agent = 'qwen'
    spec = execution.ADAPTERS[plano_agent]['delegate']
    with pytest.raises(ValueError, match='começar com'):
        execution.plan_run(pedido(plano_agent, prompt='--ajuda'),
                           _launch(plano_agent), _observado(spec['required']))


def _launch(agente='aider'):
    from ai_bridge.adapters.contract import LaunchPlan
    return LaunchPlan(executable=agente)


def test_aider_plan_carries_yes_always(tmp_path):
    """Sem --yes-always o aider pergunta antes de aplicar edição e o job travaria."""
    from ai_bridge.adapters import execution as ex

    raiz = tmp_path.resolve()
    req = ex.build_request('aider', 'lista os arquivos', raiz, mode='delegate',
                           consent=True, allowed_roots=(raiz,))
    plano = ex.plan_run(req, _launch(), {'--message': True, '--yes-always': True})
    assert plano.argv[1:] == ('--message', 'lista os arquivos', '--yes-always')
    assert plano.stdin_prompt is False


def test_aider_blocks_without_yes_always(tmp_path):
    """Flag não verificada bloqueia o plano: nada de prompt interativo em job."""
    from ai_bridge.adapters import execution as ex

    raiz = tmp_path.resolve()
    req = ex.build_request('aider', 'oi', raiz, mode='delegate', consent=True,
                           allowed_roots=(raiz,))
    try:
        ex.plan_run(req, _launch(), {'--message': True})
    except ex.Unsupported as exc:
        assert '--yes-always' in str(exc)
    else:                                  # pragma: no cover - falha do teste
        raise AssertionError('deveria bloquear sem --yes-always')


def test_vibe_plan_uses_prompt_flag(tmp_path):
    from ai_bridge.adapters import execution as ex

    raiz = tmp_path.resolve()
    req = ex.build_request('vibe', 'resuma', raiz, mode='delegate', consent=True,
                           allowed_roots=(raiz,))
    plano = ex.plan_run(req, _launch('vibe'), {'--prompt': True})
    assert plano.argv[1:] == ('-p', 'resuma')
