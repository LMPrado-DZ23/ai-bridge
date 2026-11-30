"""Revisão estruturada (F5): normalização, dedupe e verificação de linha."""
import pytest

from ai_bridge import review


def raw(**overrides):
    base = {
        'severity': 'high',
        'file': 'app.py',
        'line': 10,
        'evidence': 'return a - b',
        'remediation': 'usar +',
        'confidence': 0.8,
        'message': 'soma subtrai',
    }
    base.update(overrides)
    return base


# ─── normalização ──────────────────────────────────────────────────────────

@pytest.mark.parametrize('value,expected', [
    ('high', 'high'), ('HIGH', 'high'), ('bloqueador', 'critical'),
    ('crítico', 'critical'), ('P1', 'high'), ('obrigatório', 'high'),
    ('média', 'medium'), ('aviso', 'medium'), ('baixo', 'low'), ('nota', 'info'),
])
def test_severity_aliases_are_normalized(value, expected):
    assert review.normalize_severity(value) == expected


def test_unknown_severity_is_rejected():
    with pytest.raises(review.ReviewError, match='gravidade'):
        review.normalize_severity('urgentíssimo')


@pytest.mark.parametrize('value,expected', [
    (0.7, 0.7), ('0.5', 0.5), ('alta', 0.9), ('baixa', 0.3), ('80%', 0.8),
    (None, 0.5),
])
def test_confidence_accepts_numbers_words_and_percent(value, expected):
    assert review.normalize_confidence(value) == expected


@pytest.mark.parametrize('value', [-0.1, 1.5, 'talvez', True])
def test_confidence_out_of_range_is_rejected(value):
    with pytest.raises(review.ReviewError):
        review.normalize_confidence(value)


@pytest.mark.parametrize('path', ['/etc/passwd', 'C:\\Windows\\x', '../fora.py',
                                  'a/../../fora.py', ''])
def test_unsafe_paths_are_rejected(path):
    with pytest.raises(review.ReviewError):
        review.normalize(raw(file=path))


def test_windows_separators_become_posix():
    finding = review.normalize(raw(file='src\\app.py'))
    assert finding['file'] == 'src/app.py'


@pytest.mark.parametrize('bad', [{'line': 0}, {'line': -3}, {'line': 'dez'},
                                 {'evidence': ''}, {'file': ''}])
def test_invalid_fields_are_rejected(bad):
    with pytest.raises(review.ReviewError):
        review.normalize(raw(**bad))


def test_oversized_evidence_is_rejected():
    with pytest.raises(review.ReviewError, match='caracteres'):
        review.normalize(raw(evidence='x' * (review.MAX_TEXT + 1)))


def test_fingerprint_is_stable_and_ignores_whitespace():
    a = review.normalize(raw(evidence='return  a -  b'))
    b = review.normalize(raw(evidence='return a - b'))
    assert a['fingerprint'] == b['fingerprint']


# ─── dedupe ────────────────────────────────────────────────────────────────

def test_identical_findings_are_merged():
    merged = review.dedupe([review.normalize(raw()), review.normalize(raw())])
    assert len(merged) == 1
    assert merged[0]['merged_from'] == 1


def test_near_duplicates_on_adjacent_lines_are_merged():
    a = review.normalize(raw(line=10, message='soma subtrai', evidence='return a - b'))
    b = review.normalize(raw(line=11, message='soma subtrai valor', evidence='return a - b'))
    assert len(review.dedupe([a, b])) == 1


def test_distinct_findings_are_kept():
    merged = review.dedupe([
        review.normalize(raw(message='soma errada', evidence='return a - b')),
        review.normalize(raw(line=40, message='variável não usada', evidence='x = 1')),
    ])
    assert len(merged) == 2


def test_merge_keeps_the_highest_severity_and_confidence():
    soft = review.normalize(raw(severity='low', confidence=0.2))
    hard = review.normalize(raw(severity='critical', confidence=0.9))
    merged = review.dedupe([soft, hard])
    assert len(merged) == 1
    assert merged[0]['severity'] == 'critical'
    assert merged[0]['confidence'] == 0.9


def test_merge_records_both_origins():
    a = review.normalize(raw(origin='codex'))
    b = review.normalize(raw(origin='claude'))
    merged = review.dedupe([a, b])
    assert 'codex' in merged[0]['origin'] and 'claude' in merged[0]['origin']


def test_different_files_are_never_merged():
    a = review.normalize(raw(file='a.py'))
    b = review.normalize(raw(file='b.py'))
    assert len(review.dedupe([a, b])) == 2


# ─── verificação de linha ──────────────────────────────────────────────────

@pytest.fixture
def workspace(tmp_path):
    (tmp_path / 'app.py').write_text('linha1\nlinha2\nlinha3\n', encoding='utf-8')
    return tmp_path


def test_existing_line_is_verified(workspace):
    result = review.analyze([raw(line=2)], workspace)
    assert result['findings'][0]['line_status'] == 'verified'


def test_line_beyond_the_file_is_flagged_not_dropped(workspace):
    result = review.analyze([raw(line=99)], workspace)
    finding = result['findings'][0]
    assert finding['line_status'] == 'line_out_of_range'
    assert finding['line_count'] == 3
    assert result['counts']['unverified'] == 1


def test_missing_file_is_flagged(workspace):
    result = review.analyze([raw(file='nao-existe.py')], workspace)
    assert result['findings'][0]['line_status'] == 'missing_file'
    assert len(result['findings']) == 1          # continua visível


def test_escape_via_symlink_is_flagged(workspace, monkeypatch):
    """Symlink real quando o sistema permite; senão simula a resolução para fora.

    No Windows sem privilégio de symlink o guarda continua sendo exercitado: o
    que importa é que `verify_lines` recuse um caminho resolvido para fora do
    workspace, não como o sistema criou o link.
    """
    outside = workspace.parent / 'fora.py'
    outside.write_text('x\n', encoding='utf-8')
    link = workspace / 'link.py'
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        import pathlib

        original = pathlib.Path.resolve

        def fake_resolve(self, *args, **kwargs):
            if self.name == 'link.py':
                return outside.resolve()
            return original(self, *args, **kwargs)

        monkeypatch.setattr(pathlib.Path, 'resolve', fake_resolve)
        link.write_text('x\n', encoding='utf-8')
    result = review.analyze([raw(file='link.py')], workspace)
    assert result['findings'][0]['line_status'] == 'escapes_workspace'


# ─── pipeline e relatório ──────────────────────────────────────────────────

def test_analyze_orders_by_severity_then_confidence(workspace):
    result = review.analyze([
        raw(severity='low', confidence=0.9, line=1),
        raw(severity='critical', confidence=0.4, line=2, message='grave'),
        raw(severity='critical', confidence=0.8, line=3, message='grave demais'),
    ], workspace)
    order = [(item['severity'], item['line']) for item in result['findings']]
    assert order[0] == ('critical', 3)
    assert order[1] == ('critical', 2)


def test_counts_summarize_severity_and_verification(workspace):
    result = review.analyze([raw(line=2), raw(severity='low', line=99)], workspace)
    assert result['counts']['by_severity']['high'] == 1
    assert result['counts']['by_line_status']['verified'] == 1
    assert result['counts']['unverified'] == 1


def test_render_mentions_unverified_findings(workspace):
    text = review.render(review.analyze([raw(line=99)], workspace))
    assert 'linha line_out_of_range' in text
    assert 'não confirmada' in text
    assert 'Obrigatório' in text


def test_render_shows_remediation_and_confidence(workspace):
    text = review.render(review.analyze([raw()], workspace))
    assert 'usar +' in text and '0.8' in text


def test_analyze_rejects_non_list_and_huge_input():
    with pytest.raises(review.ReviewError):
        review.analyze('nada')
    with pytest.raises(review.ReviewError, match='findings'):
        review.analyze([raw()] * (review.MAX_FINDINGS + 1))


def test_validate_result_roundtrip(workspace):
    result = review.analyze([raw()], workspace)
    assert review.validate_result(result) is result


def test_validate_result_rejects_wrong_schema(workspace):
    result = review.analyze([raw()], workspace)
    result['schema'] = 'outro/v1'
    with pytest.raises(review.ReviewError, match='schema'):
        review.validate_result(result)


def test_validate_result_rejects_invalid_finding(workspace):
    result = review.analyze([raw()], workspace)
    result['findings'][0]['line'] = 0
    with pytest.raises(review.ReviewError):
        review.validate_result(result)


def test_render_redacts_credentials_in_evidence(workspace):
    """Relatório vai para log/CI/tela: credencial colada pelo agente não pode vazar."""
    result = review.analyze([raw(evidence='API_KEY=abcdef1234567890')], workspace)
    text = review.render(result)
    assert 'abcdef1234567890' not in text
    assert 'REDACTED' in text
