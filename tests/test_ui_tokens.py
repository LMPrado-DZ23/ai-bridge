"""Contraste WCAG AA dos tokens do design system (sem browser).

A tela Agentes foi medida em DOM real: `--faint` reprovava em 3,76:1 contra
`--panel-2`. O token foi corrigido e este teste impede a regressão no CI, onde
não há navegador.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / 'ai_bridge' / 'ui' / 'app.css').read_text(encoding='utf-8')

PANELS = ('--bg', '--panel', '--panel-2', '--panel-3')
TEXT_TOKENS = ('--text', '--muted', '--faint', '--accent', '--accent-2',
               '--ok', '--warn', '--danger')


def _hex_tokens() -> dict:
    return {name: value for name, value in re.findall(r'(--[a-z0-9-]+):\s*(#[0-9a-fA-F]{6})', CSS)}


def _rgb(value: str) -> tuple:
    value = value.lstrip('#')
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _luminance(rgb: tuple) -> float:
    def channel(v: float) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(a: tuple, b: tuple) -> float:
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def test_tokens_are_parseable():
    tokens = _hex_tokens()
    for name in PANELS + TEXT_TOKENS:
        assert name in tokens, f'token ausente: {name}'


def test_secondary_text_meets_aa_on_every_panel():
    tokens = _hex_tokens()
    for panel in PANELS:
        ratio = _ratio(_rgb(tokens['--faint']), _rgb(tokens[panel]))
        assert ratio >= 4.5, f"--faint sobre {panel} = {ratio:.2f} (<4.5)"


def test_muted_text_meets_aa_on_every_panel():
    tokens = _hex_tokens()
    for panel in PANELS:
        ratio = _ratio(_rgb(tokens['--muted']), _rgb(tokens[panel]))
        assert ratio >= 4.5, f"--muted sobre {panel} = {ratio:.2f} (<4.5)"


def test_primary_text_meets_aaa():
    tokens = _hex_tokens()
    for panel in PANELS:
        ratio = _ratio(_rgb(tokens['--text']), _rgb(tokens[panel]))
        assert ratio >= 7.0, f"--text sobre {panel} = {ratio:.2f} (<7.0)"


def test_semantic_colors_meet_aa_on_cards():
    """Bordas/crachás usam estas cores como texto sobre o cartão."""
    tokens = _hex_tokens()
    for name in ('--accent', '--accent-2', '--ok', '--warn', '--danger'):
        ratio = _ratio(_rgb(tokens[name]), _rgb(tokens['--panel-2']))
        assert ratio >= 4.5, f'{name} sobre --panel-2 = {ratio:.2f} (<4.5)'
