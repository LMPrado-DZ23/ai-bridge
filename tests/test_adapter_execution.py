"""Contrato de execução (F2): validação, argv e limites — sem executar nada."""
import pytest

from ai_bridge.adapters import execution
from ai_bridge.adapters.contract import LaunchPlan

CODEX_OBSERVED = {'exec': True, 'review': True, 'doctor': True, 'mcp': True,
                  '--sandbox': True, '--model': True, '--cd': True}
CLAUDE_OBSERVED = {'-p': True, '--print': True, '--output-format': True,
                   '--allowedTools': True, '--add-dir': True}

CODEX_PLAN = LaunchPlan(executable='node', extra_args=('codex.js',), via='node-shim',
                        script='codex.js')
CLAUDE_PLAN = LaunchPlan(executable=r'C:\claude.exe', via='native')


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    return root


def test_execution_module_does_not_decide_policy():
    """Quem decide executar é a política (runtime), não o contrato de argv."""
    assert not hasattr(execution, 'EXECUTION_ENABLED')


def test_consent_is_required(workspace):
    with pytest.raises(PermissionError):
        execution.build_request('codex', 'faca algo', workspace, mode='delegate')


def test_review_and_delegate_are_the_only_modes(workspace):
    with pytest.raises(ValueError):
        execution.build_request('codex', 'p', workspace, mode='freestyle', consent=True)


def test_empty_prompt_is_rejected(workspace):
    with pytest.raises(ValueError):
        execution.build_request('codex', '   ', workspace, mode='delegate', consent=True)


def test_limits_are_validated(workspace):
    with pytest.raises(ValueError):
        execution.build_request('codex', 'p', workspace, mode='delegate', consent=True,
                                limits=execution.Limits(timeout_seconds=0))
    with pytest.raises(ValueError):
        execution.build_request('codex', 'p', workspace, mode='delegate', consent=True,
                                limits=execution.Limits(max_output_bytes=0))


def test_workspace_must_exist_and_respect_the_allowlist(tmp_path, workspace):
    with pytest.raises(ValueError):
        execution.build_request('codex', 'p', tmp_path / 'nao-existe',
                                mode='delegate', consent=True)
    outsider = tmp_path / 'outro'
    outsider.mkdir()
    with pytest.raises(PermissionError):
        execution.build_request('codex', 'p', outsider, mode='delegate', consent=True,
                                allowed_roots=[str(workspace)])


def test_unc_workspace_is_rejected():
    with pytest.raises(ValueError):
        execution.build_request('codex', 'p', r'\\server\share', mode='delegate', consent=True)


def test_unknown_agent_has_no_execution_adapter(workspace):
    with pytest.raises(execution.Unsupported):
        execution.build_request('cursor', 'p', workspace, mode='delegate', consent=True)


def test_claude_has_no_review_mode(workspace):
    """Sem subcomando de revisão verificado, não simulamos revisão somente-leitura."""
    assert execution.supported_modes('claude') == ('delegate',)
    with pytest.raises(execution.Unsupported):
        execution.build_request('claude', 'p', workspace, mode='review', consent=True)


# ─── plano de argv ─────────────────────────────────────────────────────────

def _request(workspace, agent='codex', mode='delegate', prompt='revise o diff'):
    return execution.build_request(agent, prompt, workspace, mode=mode, consent=True)


def test_codex_delegate_sends_the_prompt_on_stdin(workspace):
    plan = execution.plan_run(_request(workspace), CODEX_PLAN, CODEX_OBSERVED)
    assert plan.argv == ('node', 'codex.js', 'exec', '-')
    assert plan.stdin_prompt is True
    assert plan.to_dict()['executed'] is False
    assert 'execution_enabled' not in plan.to_dict()


def test_codex_review_uses_the_real_review_subcommand(workspace):
    plan = execution.plan_run(_request(workspace, mode='review'), CODEX_PLAN, CODEX_OBSERVED)
    assert plan.argv == ('node', 'codex.js', 'review', '-')
    assert plan.stdin_prompt is True


def test_claude_delegate_keeps_the_prompt_in_argv_and_says_so(workspace):
    plan = execution.plan_run(_request(workspace, agent='claude'), CLAUDE_PLAN, CLAUDE_OBSERVED)
    assert plan.argv == (r'C:\claude.exe', '-p', 'revise o diff')
    assert plan.stdin_prompt is False
    assert any('argv' in warning for warning in plan.warnings)


def test_a_flag_not_observed_blocks_the_plan(workspace):
    with pytest.raises(execution.Unsupported) as excinfo:
        execution.plan_run(_request(workspace), CODEX_PLAN, {'exec': False})
    assert 'não verificadas' in str(excinfo.value)


def test_missing_launch_plan_blocks_execution(workspace):
    with pytest.raises(execution.Unsupported):
        execution.plan_run(_request(workspace), None, CODEX_OBSERVED)


def test_prompt_starting_with_dash_is_refused_when_it_would_be_argv(workspace):
    with pytest.raises(ValueError):
        execution.plan_run(_request(workspace, agent='claude', prompt='--help'),
                           CLAUDE_PLAN, CLAUDE_OBSERVED)


def test_prompt_starting_with_dash_is_fine_when_stdin_is_used(workspace):
    plan = execution.plan_run(_request(workspace, prompt='--nao-e-flag'), CODEX_PLAN,
                              CODEX_OBSERVED)
    assert plan.stdin_prompt is True
    assert '--nao-e-flag' not in plan.argv


def test_plan_never_claims_execution(workspace):
    plan = execution.plan_run(_request(workspace), CODEX_PLAN, CODEX_OBSERVED)
    payload = plan.to_dict()
    assert payload['schema'] == execution.SCHEMA
    assert payload['executed'] is False
    assert payload['cwd'] == str(workspace.resolve())
    assert any('desligada' in warning for warning in plan.warnings)
