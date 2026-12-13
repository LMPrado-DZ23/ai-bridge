"""Converte o README em HTML pronto para impressão (e depois PDF).

Sem dependência nova: o conversor cobre exatamente o subconjunto de Markdown que o
README usa (títulos, tabelas, listas, código, imagens, negrito, código inline e links).
O PDF é gerado à parte pelo Chromium, a partir deste HTML.

Uso:
    python scripts/readme_to_pdf.py            # gera docs/AI-Bridge-README.html
    python scripts/readme_to_pdf.py --check    # valida o HTML gerado
"""
from __future__ import annotations

import html
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / 'README.md'
OUTPUT = ROOT / 'docs' / 'AI-Bridge-README.html'

CSS = """
@page { size: A4; margin: 16mm 14mm; }
:root { --ink:#111; --muted:#555; --line:#d8d8d8; --accent:#5b4bd6; }
* { box-sizing: border-box; }
body { font-family: "Segoe UI", Arial, sans-serif; color: var(--ink);
       font-size: 10.5pt; line-height: 1.5; margin: 0; }
h1 { font-size: 26pt; margin: 0 0 4pt; letter-spacing: -0.02em; }
h2 { font-size: 15pt; margin: 22pt 0 8pt; padding-bottom: 4pt;
     border-bottom: 1px solid var(--line); page-break-after: avoid; }
h3 { font-size: 12pt; margin: 16pt 0 6pt; page-break-after: avoid; }
p, li { margin: 0 0 7pt; }
blockquote { margin: 0 0 10pt; padding: 6pt 10pt; border-left: 3px solid var(--accent);
             background: #f6f5ff; color: var(--muted); }
code { font-family: Consolas, "Courier New", monospace; font-size: 9pt;
       background: #f2f2f2; padding: 1pt 3pt; border-radius: 3px; }
pre { background: #f7f7f7; border: 1px solid var(--line); border-radius: 4px;
      padding: 8pt; overflow-x: auto; page-break-inside: avoid; }
pre code { background: none; padding: 0; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 12pt;
        page-break-inside: avoid; font-size: 9.5pt; }
th, td { border: 1px solid var(--line); padding: 5pt 7pt; text-align: left;
         vertical-align: top; }
th { background: #f4f4f4; }
img { max-width: 100%; border: 1px solid var(--line); border-radius: 4px; }
figure { margin: 10pt 0 14pt; page-break-inside: avoid; }
figcaption { font-size: 8.5pt; color: var(--muted); margin-top: 3pt; }
sub, .meta { font-size: 8.5pt; color: var(--muted); }
hr { border: 0; border-top: 1px solid var(--line); margin: 16pt 0; }
a { color: var(--accent); text-decoration: none; }
ul { margin: 0 0 8pt 18pt; }
"""

_IMAGE = re.compile(r'!\[([^\]]*)\]\(([^)]+)\)')
_LINK = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')
_BOLD = re.compile(r'\*\*([^*]+)\*\*')
_CODE = re.compile(r'`([^`]+)`')


def inline(text: str) -> str:
    """Aplica negrito, código e links preservando o escape de HTML."""
    placeholders: list[str] = []

    def hold(fragment: str) -> str:
        placeholders.append(fragment)
        return f'\x00{len(placeholders) - 1}\x00'

    text = _CODE.sub(lambda m: hold(f'<code>{html.escape(m.group(1))}</code>'), text)
    text = _IMAGE.sub(lambda m: hold(
        f'<img src="{html.escape(m.group(2))}" alt="{html.escape(m.group(1))}" />'), text)
    text = _LINK.sub(lambda m: hold(
        f'<a href="{html.escape(m.group(2))}">{html.escape(m.group(1))}</a>'), text)
    text = html.escape(text)
    text = _BOLD.sub(lambda m: f'<strong>{m.group(1)}</strong>', text)
    # Substituição em uma passada: um placeholder pode conter outro (código dentro
    # de link), e replace sequencial deixaria o interno sem resolver.
    pattern = re.compile(r'\x00(\d+)\x00')

    def restore(match: re.Match) -> str:
        index = int(match.group(1))
        return placeholders[index] if index < len(placeholders) else ''

    for _ in range(5):
        if '\x00' not in text:
            break
        text = pattern.sub(restore, text)
    return text


def _render_table(rows: list[str]) -> str:
    cells = [[cell.strip() for cell in row.strip().strip('|').split('|')] for row in rows]
    header, body = cells[0], cells[2:]        # cells[1] é o separador ---|---
    out = ['<table>', '<thead><tr>']
    out += [f'<th>{inline(cell)}</th>' for cell in header]
    out.append('</tr></thead><tbody>')
    for row in body:
        out.append('<tr>' + ''.join(f'<td>{inline(cell)}</td>' for cell in row) + '</tr>')
    out.append('</tbody></table>')
    return '\n'.join(out)


def convert(markdown_text: str) -> str:
    lines = markdown_text.splitlines()
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]

        if line.startswith('```'):
            index += 1
            block: list[str] = []
            while index < len(lines) and not lines[index].startswith('```'):
                block.append(lines[index])
                index += 1
            out.append('<pre><code>' + html.escape('\n'.join(block)) + '</code></pre>')
            index += 1
            continue

        if line.strip() == '---':
            out.append('<hr />')
            index += 1
            continue

        if line.startswith('|'):
            rows: list[str] = []
            while index < len(lines) and lines[index].startswith('|'):
                rows.append(lines[index])
                index += 1
            out.append(_render_table(rows))
            continue

        heading = re.match(r'^(#{1,4})\s+(.*)$', line)
        if heading:
            level = len(heading.group(1))
            out.append(f'<h{level}>{inline(heading.group(2))}</h{level}>')
            index += 1
            continue

        if line.startswith('>'):
            quote: list[str] = []
            while index < len(lines) and lines[index].startswith('>'):
                quote.append(lines[index].lstrip('>').strip())
                index += 1
            out.append('<blockquote>' + inline(' '.join(quote)) + '</blockquote>')
            continue

        if re.match(r'^<p align="center">', line):
            # bloco de imagem centralizada do README
            index += 1
            image_line = lines[index].strip() if index < len(lines) else ''
            match = re.search(r'src="([^"]+)"[^>]*alt="([^"]*)"', image_line)
            index += 1
            while index < len(lines) and lines[index].strip() != '</p>':
                index += 1
            index += 1
            if match:
                out.append('<figure><img src="' + html.escape(match.group(1))
                           + '" alt="' + html.escape(match.group(2)) + '" />'
                           + '<figcaption>' + inline(match.group(2)) + '</figcaption></figure>')
            continue

        if line.startswith('- '):
            items: list[str] = []
            while index < len(lines) and lines[index].startswith('- '):
                items.append(lines[index][2:])
                index += 1
            out.append('<ul>' + ''.join(f'<li>{inline(item)}</li>' for item in items) + '</ul>')
            continue

        if line.startswith('<sub>'):
            out.append('<p class="meta">' + inline(line[5:-6]) + '</p>')
            index += 1
            continue

        if not line.strip():
            index += 1
            continue

        paragraph = [line.strip()]
        index += 1
        while index < len(lines) and lines[index].strip() and not re.match(
                r'^(#|\||- |```|>|<p align|<sub>|---)', lines[index]):
            paragraph.append(lines[index].strip())
            index += 1
        out.append('<p>' + inline(' '.join(paragraph)) + '</p>')

    return '\n'.join(out)


def build() -> Path:
    body = convert(README.read_text(encoding='utf-8'))
    # O HTML fica em docs/: o caminho das imagens tem de ser relativo a ele, senão
    # o navegador pede docs/docs/images/... e imprime a página sem as capturas.
    body = body.replace('src="docs/', 'src="')
    stamp = date.today().isoformat()
    document = f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<title>AI Bridge — README ({stamp})</title>
<style>{CSS}</style>
</head>
<body>
{body}
</body>
</html>
"""
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(document, encoding='utf-8')
    return OUTPUT


def check(path: Path) -> int:
    text = path.read_text(encoding='utf-8')
    problems: list[str] = []
    if '<table>' not in text:
        problems.append('nenhuma tabela convertida')
    if text.count('<img ') < 5:
        problems.append('menos de 5 imagens no HTML')
    if '\x00' in text:
        problems.append('placeholder não resolvido')
    if re.search(r'^\|', text, re.MULTILINE):
        problems.append('linha de tabela crua sobrou no HTML')
    for rel in re.findall(r'src="([^"]+)"', text):
        if rel.startswith('http'):
            continue
        if not (OUTPUT.parent / rel).is_file():
            problems.append(f'imagem ausente: {rel}')
    print(f'HTML: {path} ({len(text)} bytes)')
    for problem in problems:
        print(f'  PROBLEMA: {problem}')
    if not problems:
        print('  ok: tabelas, imagens e placeholders')
    return 1 if problems else 0


if __name__ == '__main__':
    target = build()
    code = check(target) if '--check' in sys.argv else 0
    if '--check' not in sys.argv:
        print(f'HTML gerado: {target}')
    raise SystemExit(code)
