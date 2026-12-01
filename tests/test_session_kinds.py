"""R2 — tipos de sessão: nada é chamado de retomada nativa sem prova."""
from ai_bridge import session_kinds as sk


def test_four_kinds_are_distinct_and_named():
    dados = sk.kinds()
    ids = [item['id'] for item in dados['kinds']]
    assert ids == ['native', 'supervisor', 'handoff', 'rerun']
    rotulos = [item['label'] for item in dados['kinds']]
    assert len(set(rotulos)) == 4


def test_native_resume_is_never_proven_by_default():
    dados = sk.kinds()
    assert 'native' in dados['unproven']
    assert 'native' not in dados['proven']
    nativo = next(item for item in dados['kinds'] if item['id'] == 'native')
    assert nativo['proven'] is False
    assert nativo['requires_agent_support'] is True
    assert nativo['reason']


def test_context_transfer_is_not_native_resume():
    """handoff/rerun são sempre classificados como tal, nunca como nativo."""
    dados = sk.kinds()
    por_id = {item['id']: item for item in dados['kinds']}
    assert por_id['handoff']['proven'] is True
    assert por_id['rerun']['proven'] is True
    assert 'retomada' not in por_id['rerun']['what'].lower()
    assert 'job novo' in por_id['rerun']['what']


def test_for_agent_lists_only_supported_kinds():
    dados = sk.for_agent('codex')
    assert dados['available'] == ['supervisor', 'handoff', 'rerun']
    assert dados['native_resume'] is False
    assert 'nativa' in dados['native_reason'] or 'retomada' in dados['native_reason']


def test_for_agent_rejects_empty():
    assert sk.for_agent('')['ok'] is False


def test_describe_always_states_the_rule():
    linhas = sk.describe()
    assert any('regra:' in linha for linha in linhas)
    assert any('nunca' in linha for linha in linhas)
    assert len(linhas) == 2 + len(sk.KINDS)


def test_schema_is_declared():
    assert sk.kinds()['schema'] == sk.SCHEMA == 'ai_bridge.session_kinds/v1'
