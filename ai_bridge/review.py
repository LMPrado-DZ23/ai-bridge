"""Revisão estruturada (F5): findings normalizados, deduplicados e verificados.

O V4 exige *"Review com findings estruturados (severity, file, line, evidence,
remediation, confidence), deduplicação, verificação de linhas e evidências"*.

Este módulo não interpreta texto livre de agente: recebe uma lista estruturada,
**valida**, **deduplica** e **verifica** cada apontamento contra o workspace.
Um finding cuja linha não existe nunca é descartado em silêncio — ele é marcado
como não verificado e continua visível.
"""
from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import Path

SCHEMA = 'ai_bridge.review/v1'
MAX_FINDINGS = 500
MAX_TEXT = 4000

# Ordem de gravidade (maior primeiro) e rótulo em português.
SEVERITY_ORDER = ('critical', 'high', 'medium', 'low', 'info')
SEVERITY_LABEL = {
    'critical': 'Bloqueador',
    'high': 'Obrigatório',
    'medium': 'Observação',
    'low': 'Observação',
    'info': 'Nota',
}
# Sinônimos aceitos na entrada, normalizados para a escala acima.
_SEVERITY_ALIASES = {
    'blocker': 'critical', 'bloqueador': 'critical', 'critico': 'critical',
    'crítico': 'critical', 'p0': 'critical', 'p1': 'high',
    'obrigatorio': 'high', 'obrigatório': 'high', 'major': 'high',
    'error': 'high', 'erro': 'high',
    'moderate': 'medium', 'medio': 'medium', 'médio': 'medium',
    'media': 'medium', 'média': 'medium', 'minor': 'low',
    'observacao': 'medium', 'observação': 'medium', 'warning': 'medium',
    'aviso': 'medium', 'p2': 'medium',
    'baixo': 'low', 'trivial': 'low', 'p3': 'low', 'nit': 'low',
    'note': 'info', 'nota': 'info', 'informacao': 'info', 'informação': 'info',
}
_CONFIDENCE_ALIASES = {
    'alta': 0.9, 'alto': 0.9, 'high': 0.9,
    'media': 0.6, 'média': 0.6, 'medio': 0.6, 'médio': 0.6, 'medium': 0.6,
    'baixa': 0.3, 'baixo': 0.3, 'low': 0.3,
}
_REQUIRED = ('file', 'line', 'evidence')
DEDUPE_RATIO = 0.85


class ReviewError(ValueError):
    """Finding inválido — o chamador decide parar ou corrigir."""


def normalize_severity(value) -> str:
    text = str(value or '').strip().lower()
    if text in SEVERITY_ORDER:
        return text
    alias = _SEVERITY_ALIASES.get(text)
    if alias:
        return alias
    raise ReviewError(f'gravidade desconhecida: {value!r}')


def normalize_confidence(value) -> float:
    if value is None or value == '':
        return 0.5
    if isinstance(value, bool):
        raise ReviewError('confiança inválida: booleano')
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().lower()
        if text in _CONFIDENCE_ALIASES:
            number = _CONFIDENCE_ALIASES[text]
        else:
            try:
                number = float(text.replace('%', '')) / (100 if '%' in text else 1)
            except ValueError as exc:
                raise ReviewError(f'confiança inválida: {value!r}') from exc
    if not 0.0 <= number <= 1.0:
        raise ReviewError(f'confiança fora de 0..1: {number}')
    return round(number, 2)


def _safe_file(path) -> str:
    """Caminho relativo ao workspace, sem escapar dele."""
    text = str(path or '').strip().replace('\\', '/')
    if not text:
        raise ReviewError('finding sem arquivo')
    if text.startswith('/') or re.match(r'^[A-Za-z]:', text):
        raise ReviewError(f'arquivo precisa ser relativo ao workspace: {text}')
    parts = [part for part in text.split('/') if part not in ('', '.')]
    if any(part == '..' for part in parts):
        raise ReviewError(f'arquivo escapa do workspace: {text}')
    if not parts:
        raise ReviewError('finding sem arquivo')
    return '/'.join(parts)


def _text(value, field: str, *, required: bool = False) -> str:
    text = str(value if value is not None else '').strip()
    if required and not text:
        raise ReviewError(f'finding sem {field}')
    if len(text) > MAX_TEXT:
        raise ReviewError(f'{field} acima de {MAX_TEXT} caracteres')
    return text


def normalize(raw: dict, *, origin: str = '') -> dict:
    """Valida e normaliza um finding. Levanta `ReviewError` se inválido."""
    if not isinstance(raw, dict):
        raise ReviewError('finding precisa ser um objeto')
    try:
        line = int(str(raw.get('line', '')).strip())
    except (TypeError, ValueError) as exc:
        raise ReviewError(f'linha inválida: {raw.get("line")!r}') from exc
    if line < 1:
        raise ReviewError(f'linha precisa ser >= 1: {line}')

    finding = {
        'severity': normalize_severity(raw.get('severity')),
        'file': _safe_file(raw.get('file')),
        'line': line,
        'evidence': _text(raw.get('evidence'), 'evidência', required=True),
        'remediation': _text(raw.get('remediation'), 'correção'),
        'confidence': normalize_confidence(raw.get('confidence')),
        'origin': _text(origin or raw.get('origin') or '', 'origem'),
        'message': _text(raw.get('message') or raw.get('title') or '', 'mensagem'),
        'line_status': 'unchecked',
        'merged_from': 0,
    }
    finding['fingerprint'] = fingerprint(finding)
    return finding


def fingerprint(finding: dict) -> str:
    """Identidade estável para deduplicação e para relatório."""
    basis = '|'.join([
        finding.get('file', ''),
        str(finding.get('line', 0)),
        re.sub(r'\s+', ' ', str(finding.get('evidence', '')).lower())[:200],
    ])
    return hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]


def _similar(a: dict, b: dict) -> bool:
    if a['file'] != b['file']:
        return False
    if abs(int(a['line']) - int(b['line'])) > 2:
        return False
    left = f"{a['message']} {a['evidence']}".lower()
    right = f"{b['message']} {b['evidence']}".lower()
    return difflib.SequenceMatcher(None, left, right).ratio() >= DEDUPE_RATIO


def dedupe(findings) -> list[dict]:
    """Junta findings equivalentes, preservando o mais grave e a maior confiança."""
    unique: list[dict] = []
    for finding in findings:
        match = next((item for item in unique if item['fingerprint'] == finding['fingerprint']
                      or _similar(item, finding)), None)
        if match is None:
            unique.append(dict(finding))
            continue
        kept = match
        if SEVERITY_ORDER.index(finding['severity']) < SEVERITY_ORDER.index(kept['severity']):
            kept['severity'] = finding['severity']
        kept['confidence'] = max(kept['confidence'], finding['confidence'])
        if len(finding['evidence']) > len(kept['evidence']):
            kept['evidence'] = finding['evidence']
        if finding['remediation'] and not kept['remediation']:
            kept['remediation'] = finding['remediation']
        kept['merged_from'] = kept.get('merged_from', 0) + 1
        if finding.get('origin') and finding['origin'] not in kept.get('origin', ''):
            kept['origin'] = ', '.join(part for part in (kept['origin'], finding['origin']) if part)
    return unique


def verify_lines(findings, workspace) -> list[dict]:
    """Confere arquivo e linha de cada finding. Nunca descarta: marca o estado."""
    root = Path(workspace)
    for finding in findings:
        target = (root / finding['file']).resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError:
            finding['line_status'] = 'escapes_workspace'
            continue
        if not target.is_file():
            finding['line_status'] = 'missing_file'
            continue
        try:
            total = len(target.read_text(encoding='utf-8', errors='replace').splitlines())
        except OSError:
            finding['line_status'] = 'unreadable'
            continue
        finding['line_status'] = 'verified' if finding['line'] <= total else 'line_out_of_range'
        finding['line_count'] = total
    return findings


def sort_key(finding: dict):
    return (SEVERITY_ORDER.index(finding['severity']), -finding['confidence'],
            finding['file'], finding['line'])


def analyze(raw_findings, workspace=None, *, origin: str = '') -> dict:
    """Pipeline completo: normaliza, deduplica, verifica e ordena."""
    if not isinstance(raw_findings, list):
        raise ReviewError('lista de findings esperada')
    if len(raw_findings) > MAX_FINDINGS:
        raise ReviewError(f'mais de {MAX_FINDINGS} findings')

    findings = [normalize(item, origin=origin) for item in raw_findings]
    findings = dedupe(findings)
    if workspace is not None:
        findings = verify_lines(findings, workspace)
    findings.sort(key=sort_key)
    return {
        'schema': SCHEMA,
        'findings': findings,
        'counts': counts(findings),
        'total': len(findings),
    }


def counts(findings) -> dict:
    by_severity = {level: 0 for level in SEVERITY_ORDER}
    by_status: dict[str, int] = {}
    for finding in findings:
        by_severity[finding['severity']] = by_severity.get(finding['severity'], 0) + 1
        status = finding.get('line_status', 'unchecked')
        by_status[status] = by_status.get(status, 0) + 1
    return {'by_severity': by_severity, 'by_line_status': by_status,
            'unverified': sum(value for key, value in by_status.items() if key != 'verified')}


def _safe(text) -> str:
    """Redige credenciais no que vai para tela/log/relatório."""
    from .context_exchange import redact

    return redact(str(text or ''))


def render(result: dict, *, heading: bool = True) -> str:
    """Markdown legível, com o estado da verificação por linha.

    O texto livre passa por redaction: relatório vai para log de CI e para a UI,
    e um agente pode ter colado uma credencial na evidência.
    """
    lines = [f"## Revisão — {result.get('total', 0)} achado(s)", ''] if heading else ['']
    for finding in result.get('findings', []):
        label = SEVERITY_LABEL.get(finding['severity'], finding['severity'])
        status = finding.get('line_status', 'unchecked')
        marker = '' if status == 'verified' else f" _(linha {status})_"
        head = f"- **[{label}]** `{finding['file']}:{finding['line']}`{marker}"
        if finding.get('message'):
            head += f" — {_safe(finding['message'])}"
        lines.append(head)
        if finding.get('evidence'):
            lines.append(f"  - evidência: {_safe(finding['evidence'])}")
        if finding.get('remediation'):
            lines.append(f"  - correção: {_safe(finding['remediation'])}")
        if finding.get('confidence'):
            lines.append(f"  - confiança: {finding['confidence']}")
        if finding.get('merged_from'):
            lines.append(f"  - duplicados agregados: {finding['merged_from']}")
    unverified = result.get('counts', {}).get('unverified', 0)
    if unverified:
        lines.append('')
        lines.append(f'> {unverified} achado(s) com linha não confirmada.')
    return '\n'.join(lines) + '\n'


def validate_result(payload) -> dict:
    """Valida um resultado já produzido (para consumir de outro agente)."""
    if not isinstance(payload, dict):
        raise ReviewError('resultado precisa ser um objeto')
    if payload.get('schema') != SCHEMA:
        raise ReviewError(f"schema inesperado: {payload.get('schema')!r}")
    findings = payload.get('findings')
    if not isinstance(findings, list):
        raise ReviewError('resultado sem lista de findings')
    for finding in findings:
        normalize(finding, origin=finding.get('origin', '') if isinstance(finding, dict) else '')
    return payload
