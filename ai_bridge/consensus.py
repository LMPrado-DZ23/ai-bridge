"""Consenso adversarial (F5): opiniões independentes, divergências e síntese.

O V4 exige *"Consensus com opiniões independentes, síntese e divergências; não
inventar validação. Sem auto-merge."* e, na orquestração, que o consenso registre
divergências, evidências e confiança, e que **maioria não substitui testes**.

Regras aplicadas:

* cada revisor é identificado; opinião duplicada do mesmo revisor é recusada;
* menos de dois revisores **não** é consenso (`insufficient`);
* veredito dividido é `divergent` — nunca vira aprovação por maioria;
* um achado crítico reprova independentemente da votação, e isso fica registrado;
* `auto_merge` é sempre `false` e a decisão final é humana;
* findings de todos os revisores são mesclados e deduplicados, preservando origem.
"""
from __future__ import annotations

from . import review

SCHEMA = 'ai_bridge.consensus/v1'
MIN_REVIEWERS = 2
MAX_REVIEWERS = 12
VERDICTS = ('approve', 'reject', 'abstain')
_VERDICT_ALIASES = {
    'aprovado': 'approve', 'aprovar': 'approve', 'ok': 'approve', 'pass': 'approve',
    'reprovado': 'reject', 'reprovar': 'reject', 'fail': 'reject', 'blocked': 'reject',
    'abstencao': 'abstain', 'abstenção': 'abstain', 'abster': 'abstain', 'skip': 'abstain',
}


class ConsensusError(ValueError):
    """Opinião inválida ou consenso impossível de sintetizar."""


def normalize_verdict(value) -> str:
    text = str(value or '').strip().lower()
    if text in VERDICTS:
        return text
    alias = _VERDICT_ALIASES.get(text)
    if alias:
        return alias
    raise ConsensusError(f'veredito desconhecido: {value!r}')


def normalize_opinion(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ConsensusError('opinião precisa ser um objeto')
    reviewer = str(raw.get('reviewer') or raw.get('agent') or '').strip()
    if not reviewer:
        raise ConsensusError('opinião sem revisor')
    if len(reviewer) > 60:
        raise ConsensusError('nome de revisor acima de 60 caracteres')

    notes = str(raw.get('notes') or '').strip()
    if len(notes) > review.MAX_TEXT:
        raise ConsensusError('notas acima do limite')

    try:
        confidence = review.normalize_confidence(raw.get('confidence'))
    except review.ReviewError as exc:
        raise ConsensusError(str(exc)) from exc

    findings = raw.get('findings') or []
    if not isinstance(findings, list):
        raise ConsensusError('findings precisa ser uma lista')
    normalized = [review.normalize(item, origin=reviewer) for item in findings]

    return {
        'reviewer': reviewer,
        'verdict': normalize_verdict(raw.get('verdict')),
        'confidence': confidence,
        'notes': notes,
        'findings': normalized,
    }


def _divergences(opinions) -> list[dict]:
    """Pares de revisores com vereditos incompatíveis (ignora abstenções)."""
    voters = [item for item in opinions if item['verdict'] != 'abstain']
    divergences = []
    for index, left in enumerate(voters):
        for right in voters[index + 1:]:
            if left['verdict'] != right['verdict']:
                divergences.append({
                    'between': [left['reviewer'], right['reviewer']],
                    'verdicts': [left['verdict'], right['verdict']],
                    'confidences': [left['confidence'], right['confidence']],
                })
    return divergences


def synthesize(raw_opinions, *, workspace=None) -> dict:
    """Sintetiza o consenso. Nunca aprova por maioria e nunca faz merge."""
    if not isinstance(raw_opinions, list):
        raise ConsensusError('lista de opiniões esperada')
    if len(raw_opinions) > MAX_REVIEWERS:
        raise ConsensusError(f'mais de {MAX_REVIEWERS} revisores')

    opinions = [normalize_opinion(item) for item in raw_opinions]
    reviewers = [item['reviewer'] for item in opinions]
    duplicates = sorted({name for name in reviewers if reviewers.count(name) > 1})
    if duplicates:
        raise ConsensusError(f'revisor duplicado: {duplicates}')

    merged = review.dedupe([finding for item in opinions for finding in item['findings']])
    if workspace is not None:
        review.verify_lines(merged, workspace)
    merged.sort(key=review.sort_key)

    counts = {verdict: sum(1 for item in opinions if item['verdict'] == verdict)
              for verdict in VERDICTS}
    critical = [finding for finding in merged if finding['severity'] == 'critical']
    divergences = _divergences(opinions)
    voters = counts['approve'] + counts['reject']

    reason = ''
    if len(opinions) < MIN_REVIEWERS:
        decision = 'insufficient'
        reason = f'consenso exige ao menos {MIN_REVIEWERS} revisores independentes'
    elif critical:
        decision = 'rejected'
        reason = f'{len(critical)} achado(s) crítico(s) reprovam independentemente da votação'
    elif voters == 0:
        decision = 'insufficient'
        reason = 'todos os revisores se abstiveram'
    elif counts['reject'] and counts['approve']:
        decision = 'divergent'
        reason = 'vereditos divididos: decisão humana obrigatória'
    elif counts['reject']:
        decision = 'rejected'
        reason = 'todos os revisores que votaram reprovaram'
    else:
        decision = 'approved'
        reason = 'todos os revisores que votaram aprovaram'

    return {
        'schema': SCHEMA,
        'decision': decision,
        'reason': reason,
        'auto_merge': False,
        'requires_human_approval': True,
        'reviewers': [{'reviewer': item['reviewer'], 'verdict': item['verdict'],
                       'confidence': item['confidence'],
                       'findings': len(item['findings'])} for item in opinions],
        'counts': counts,
        'divergences': divergences,
        'findings': merged,
        'finding_counts': review.counts(merged),
        'critical_findings': len(critical),
        'consensus_confidence': round(
            min((item['confidence'] for item in opinions if item['verdict'] != 'abstain'),
                default=0.0), 2),
    }


def render(result: dict) -> str:
    """Markdown com a decisão, a divergência e os achados agregados."""
    decision = result.get('decision', '')
    lines = [f"## Consenso — {decision}", '', f"_{result.get('reason', '')}_", '']
    lines.append(f"- revisores: {len(result.get('reviewers', []))}")
    counts = result.get('counts', {})
    lines.append(f"- votos: aprovar {counts.get('approve', 0)} · reprovar "
                 f"{counts.get('reject', 0)} · abster {counts.get('abstain', 0)}")
    lines.append(f"- confiança mínima entre quem votou: {result.get('consensus_confidence', 0)}")
    lines.append('- merge automático: **não** (decisão humana)')
    if result.get('divergences'):
        lines.append('')
        lines.append('### Divergências')
        for item in result['divergences']:
            left, right = item['between']
            lines.append(f"- {left} ({item['verdicts'][0]}) × {right} ({item['verdicts'][1]})")
    if result.get('findings'):
        lines.append('')
        lines.append('### Achados agregados')
        lines.append(review.render({'total': len(result['findings']),
                                    'findings': result['findings'],
                                    'counts': result.get('finding_counts', {})},
                                   heading=False).strip())
    return '\n'.join(lines) + '\n'


def validate_result(payload) -> dict:
    if not isinstance(payload, dict):
        raise ConsensusError('resultado precisa ser um objeto')
    if payload.get('schema') != SCHEMA:
        raise ConsensusError(f"schema inesperado: {payload.get('schema')!r}")
    if payload.get('auto_merge') is not False:
        raise ConsensusError('consenso não pode autorizar merge automático')
    if payload.get('decision') not in ('approved', 'rejected', 'divergent', 'insufficient'):
        raise ConsensusError(f"decisão inesperada: {payload.get('decision')!r}")
    if not isinstance(payload.get('findings'), list):
        raise ConsensusError('resultado sem achados')
    for finding in payload['findings']:
        review.normalize(finding, origin=finding.get('origin', '') if isinstance(finding, dict) else '')
    return payload
