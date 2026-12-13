"""Consenso adversarial (F5): independência, divergência e ausência de auto-merge."""
import pytest

from ai_bridge import consensus


def opinion(reviewer, verdict='approve', *, findings=(), confidence=0.8, notes=''):
    return {'reviewer': reviewer, 'verdict': verdict, 'confidence': confidence,
            'findings': list(findings), 'notes': notes}


def finding(severity='medium', line=1, file='app.py'):
    return {'severity': severity, 'file': file, 'line': line,
            'evidence': 'evidência', 'remediation': 'corrigir', 'confidence': 0.8}


# ─── normalização ──────────────────────────────────────────────────────────

@pytest.mark.parametrize('value,expected', [
    ('approve', 'approve'), ('aprovado', 'approve'), ('OK', 'approve'),
    ('reject', 'reject'), ('reprovado', 'reject'), ('fail', 'reject'),
    ('abstain', 'abstain'), ('abstenção', 'abstain'), ('skip', 'abstain'),
])
def test_verdict_aliases(value, expected):
    assert consensus.normalize_verdict(value) == expected


def test_unknown_verdict_is_rejected():
    with pytest.raises(consensus.ConsensusError, match='veredito'):
        consensus.normalize_verdict('talvez')


def test_opinion_requires_a_reviewer():
    with pytest.raises(consensus.ConsensusError, match='revisor'):
        consensus.normalize_opinion({'verdict': 'approve'})


def test_findings_are_normalized_with_origin():
    item = consensus.normalize_opinion(opinion('codex', findings=[finding()]))
    assert item['findings'][0]['origin'] == 'codex'


def test_duplicate_reviewer_is_refused():
    with pytest.raises(consensus.ConsensusError, match='duplicado'):
        consensus.synthesize([opinion('codex'), opinion('codex', 'reject')])


def test_more_than_the_maximum_is_refused():
    with pytest.raises(consensus.ConsensusError, match='revisores'):
        consensus.synthesize([opinion(f'r{i}') for i in range(consensus.MAX_REVIEWERS + 1)])


# ─── decisões ──────────────────────────────────────────────────────────────

def test_unanimous_approval():
    result = consensus.synthesize([opinion('codex'), opinion('claude')])
    assert result['decision'] == 'approved'
    assert result['divergences'] == []


def test_unanimous_rejection():
    result = consensus.synthesize([opinion('codex', 'reject'), opinion('claude', 'reject')])
    assert result['decision'] == 'rejected'


def test_split_verdicts_are_divergent_not_approved():
    """Maioria não aprova: dois aprovando e um reprovando continua divergente."""
    result = consensus.synthesize([
        opinion('a'), opinion('b'), opinion('c', 'reject')])
    assert result['decision'] == 'divergent'
    assert result['divergences']
    assert result['requires_human_approval'] is True


def test_single_reviewer_is_insufficient():
    result = consensus.synthesize([opinion('codex')])
    assert result['decision'] == 'insufficient'
    assert 'independentes' in result['reason']


def test_all_abstain_is_insufficient():
    result = consensus.synthesize([opinion('a', 'abstain'), opinion('b', 'abstain')])
    assert result['decision'] == 'insufficient'


def test_critical_finding_rejects_even_with_unanimous_approval():
    result = consensus.synthesize([
        opinion('codex', findings=[finding('critical')]),
        opinion('claude', findings=[finding('critical')]),
    ])
    assert result['decision'] == 'rejected'
    assert 'crítico' in result['reason']
    assert result['critical_findings'] == 1          # deduplicado entre revisores


def test_low_findings_do_not_block_approval():
    result = consensus.synthesize([
        opinion('codex', findings=[finding('low')]),
        opinion('claude', findings=[finding('low')]),
    ])
    assert result['decision'] == 'approved'
    assert len(result['findings']) == 1


# ─── independência, divergência e merge ────────────────────────────────────

def test_divergence_names_the_reviewers_and_verdicts():
    result = consensus.synthesize([opinion('codex'), opinion('claude', 'reject')])
    divergence = result['divergences'][0]
    assert set(divergence['between']) == {'codex', 'claude'}
    assert set(divergence['verdicts']) == {'approve', 'reject'}


def test_abstentions_do_not_create_divergence():
    result = consensus.synthesize([opinion('a'), opinion('b', 'abstain')])
    assert result['decision'] == 'approved'
    assert result['divergences'] == []


def test_merge_is_never_allowed():
    result = consensus.synthesize([opinion('a'), opinion('b')])
    assert result['auto_merge'] is False
    assert result['requires_human_approval'] is True


def test_findings_from_all_reviewers_are_merged_with_origin():
    result = consensus.synthesize([
        opinion('codex', findings=[finding('high')]),
        opinion('claude', findings=[finding('high')]),
    ])
    assert len(result['findings']) == 1
    assert 'codex' in result['findings'][0]['origin']
    assert 'claude' in result['findings'][0]['origin']


def test_consensus_confidence_ignores_abstainers():
    result = consensus.synthesize([
        opinion('a', confidence=0.9), opinion('b', confidence=0.6),
        opinion('c', 'abstain', confidence=0.1)])
    assert result['consensus_confidence'] == 0.6


def test_line_verification_applies_to_the_merged_findings(tmp_path):
    (tmp_path / 'app.py').write_text('a\nb\n', encoding='utf-8')
    result = consensus.synthesize([
        opinion('codex', findings=[finding(line=1)]),
        opinion('claude', findings=[finding(line=99)]),
    ], workspace=tmp_path)
    statuses = sorted(item['line_status'] for item in result['findings'])
    assert statuses == ['line_out_of_range', 'verified']


# ─── conteúdo hostil e relatório ──────────────────────────────────────────

def test_oversized_notes_are_refused():
    with pytest.raises(consensus.ConsensusError, match='notas'):
        consensus.normalize_opinion(opinion('a', notes='x' * 5000))


def test_markdown_in_notes_does_not_break_the_report():
    hostile = 'conclusão ```\n## título falso\n- **nada**'
    result = consensus.synthesize([opinion('a', notes=hostile), opinion('b')])
    text = consensus.render(result)
    assert text.startswith('## Consenso')
    assert '```' not in text.split('## Consenso', 1)[1].split('###', 1)[0]


def test_render_shows_decision_and_no_auto_merge():
    text = consensus.render(consensus.synthesize([opinion('a'), opinion('b')]))
    assert 'approved' in text
    assert 'merge automático: **não**' in text


def test_render_marks_divergence():
    text = consensus.render(consensus.synthesize([opinion('a'), opinion('b', 'reject')]))
    assert '### Divergências' in text
    assert 'divergent' in text


def test_validate_result_roundtrip():
    result = consensus.synthesize([opinion('a'), opinion('b')])
    assert consensus.validate_result(result) is result


@pytest.mark.parametrize('mutation,message', [
    ({'schema': 'outro/v1'}, 'schema'),
    ({'auto_merge': True}, 'merge'),
    ({'decision': 'talvez'}, 'decisão'),
    ({'findings': 'nada'}, 'achados'),
])
def test_validate_result_rejects_bad_payloads(mutation, message):
    result = dict(consensus.synthesize([opinion('a'), opinion('b')]))
    result.update(mutation)
    with pytest.raises(consensus.ConsensusError, match=message):
        consensus.validate_result(result)
