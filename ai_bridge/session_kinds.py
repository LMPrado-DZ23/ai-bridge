"""Tipos de sessão — R2.

O requisito é explícito: distinguir **sessão nativa**, **sessão do supervisor**,
**transferência de contexto portátil** e **nova execução baseada em contexto anterior**, e
nunca apresentar reconstrução de contexto como retomada nativa.

Nada aqui "retoma" nada: o módulo só classifica o que cada caminho realmente é, com
`proven=False` quando não há execução real que comprove. Retomada nativa só passa a ser
verdadeira quando o agente declarar suporte oficial **e** isso for medido.
"""
from __future__ import annotations

SCHEMA = 'ai_bridge.session_kinds/v1'

KINDS: dict[str, dict] = {
    'native': {
        'label': 'sessão nativa do agente',
        'what': 'a CLI do agente continua a própria sessão (id/sessão dele)',
        'how': 'exige flag/API de retomada documentada pelo próprio agente',
        'requires_agent_support': True,
        'proven': False,
        'reason': 'nenhum agente instalado declara retomada oficial verificada neste host',
    },
    'supervisor': {
        'label': 'sessão do supervisor',
        'what': 'fila persistente do AI Bridge: job com lease, heartbeat e cancelamento',
        'how': 'ai-bridge jobs submit/status/cancel',
        'requires_agent_support': False,
        'proven': True,
        'reason': 'testado na suíte (claim atômico, reclaim, cancelamento confirmado)',
    },
    'handoff': {
        'label': 'transferência de contexto portátil',
        'what': 'documento versionado com objetivo, decisões, diff e testes',
        'how': 'ai-bridge handoff export/validate (formato ai_bridge.handoff/v1)',
        'requires_agent_support': False,
        'proven': True,
        'reason': 'formato versionado, com redaction, hash e consentimento de destino',
    },
    'rerun': {
        'label': 'nova execução a partir de contexto anterior',
        'what': 'job novo, com o contexto anterior anexado ao prompt',
        'how': 'ai-bridge jobs submit --prompt "<handoff + tarefa>"',
        'requires_agent_support': False,
        'proven': True,
        'reason': 'é um job novo: nada é retomado, o contexto é reenviado',
    },
}


def kinds() -> dict:
    """Catálogo dos quatro tipos, com o que cada um é e se está comprovado."""
    return {
        'ok': True,
        'schema': SCHEMA,
        'kinds': [{'id': chave, **valor} for chave, valor in KINDS.items()],
        'proven': sorted(chave for chave, valor in KINDS.items() if valor['proven']),
        'unproven': sorted(chave for chave, valor in KINDS.items() if not valor['proven']),
        'rule': ('reconstrução de contexto nunca é reportada como retomada nativa; '
                 'só é nativa quando o agente declara suporte e a execução comprova'),
    }


def for_agent(agent: str) -> dict:
    """Quais tipos valem para um agente. Nativa só com prova declarada e medida."""
    nativo = False
    motivo = KINDS['native']['reason']
    if not agent:
        return {'ok': False, 'error': 'agente vazio', 'schema': SCHEMA}

    disponiveis = [chave for chave, valor in KINDS.items()
                   if not valor['requires_agent_support']]
    if nativo:
        disponiveis.insert(0, 'native')
    return {
        'ok': True,
        'schema': SCHEMA,
        'agent': agent,
        'available': disponiveis,
        'native_resume': nativo,
        'native_reason': motivo,
        'labels': {chave: KINDS[chave]['label'] for chave in disponiveis},
    }


def describe(payload: dict | None = None) -> list[str]:
    dados = payload or kinds()
    linhas = ['tipo de sessão            comprovado  o que é']
    for item in dados['kinds']:
        linhas.append(f"{item['id']:24} {'sim' if item['proven'] else 'não':10}  "
                      f"{item['what']}")
    linhas.append('regra: ' + dados['rule'])
    return linhas
