import pytest
from ai_bridge.agents import delegate, discover


@pytest.fixture(autouse=True)
def _legacy_delegate_opt_in(monkeypatch):
    """A via legada (`agents.delegate`) só roda com opt-in explícito desde 2026-12-01.

    A produção usa `runtime.submit`; estes testes exercitam a suíte histórica do `Popen`
    direto, então ligam a flag aqui — e ela continua desligada em qualquer execução real.
    """
    from ai_bridge import agents

    monkeypatch.setenv(agents.LEGACY_DELEGATE_ENV, '1')

def test_consent_required():
    with pytest.raises(PermissionError):
        delegate("codex", "review", ".")

@pytest.mark.parametrize("agent,prompt", [("unknown","hello"),("codex",""),("codex","--help")])
def test_invalid_request(agent,prompt):
    with pytest.raises(ValueError):
        delegate(agent,prompt,".",consent=True)

def test_discovery():
    # Desde o R4 (2026-12-01) qwen e kimi também lançam: o `--help` deles
    # documenta `-p/--prompt` não-interativo, e o adaptador exige lançamento.
    assert set(discover()) == {"codex", "claude", "cursor", "copilot", "gemini", "aider", "vibe",
                               "opencode", "qwen", "kimi"}


def test_legacy_delegate_is_off_by_default(monkeypatch):
    """Sem opt-in explícito a via legada recusa: religar um botão antigo falha alto.

    A execução de produção é `runtime.submit` (política + aprovação); este teste garante
    que a segunda via não volte a rodar por acidente.
    """
    from ai_bridge import agents

    monkeypatch.delenv(agents.LEGACY_DELEGATE_ENV, raising=False)
    with pytest.raises(RuntimeError, match='runtime.submit'):
        agents.delegate('codex', 'review', '.', consent=True)


def test_production_code_never_calls_the_legacy_delegate():
    """Só a suíte histórica usa `delegate`; o app não pode ter chamada em produção."""
    import pathlib

    raiz = pathlib.Path(__file__).resolve().parents[1] / 'ai_bridge'
    infratores = []
    for arquivo in raiz.rglob('*.py'):
        if arquivo.name == 'agents.py':
            continue
        for numero, linha in enumerate(arquivo.read_text(encoding='utf-8').splitlines(), 1):
            if 'agents.delegate(' in linha or ('delegate(' in linha and 'runtime' in linha
                                               and arquivo.name == 'runtime.py'):
                infratores.append(f'{arquivo.name}:{numero}')
    assert not infratores, f'via legada referenciada em produção: {infratores}'
