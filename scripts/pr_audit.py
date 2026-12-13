"""Auditoria adversarial do PR — diff contra a base, sem julgamento automático.

Responde perguntas que uma revisão humana faria, com evidência:

* o que mudou (commits, arquivos, linhas);
* algum segredo entrou? (padrões de chave + arquivos que nunca deveriam ser versionados)
* algum teste foi **removido, desativado ou afrouxado**? (testes apagados, `skip` novo,
  asserts removidos);
* houve merge commit, tag pública ou reescrita de história?
* o que ainda está pendente e depende do proprietário.

O script não altera nada: só lê o git.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

SCHEMA = 'ai_bridge.pr_audit/v1'
BASE_PADRAO = 'main'

# Padrões de segredo. Deliberadamente específicos: falso positivo custa revisão manual.
SEGREDOS = (
    ('anthropic', re.compile(r'sk-ant-[A-Za-z0-9_\-]{16,}')),
    ('openai', re.compile(r'sk-(?:proj-)?[A-Za-z0-9]{20,}')),
    ('github', re.compile(r'gh[pousr]_[A-Za-z0-9]{20,}')),
    ('google', re.compile(r'AIza[0-9A-Za-z_\-]{30,}')),
    ('aws', re.compile(r'AKIA[0-9A-Z]{16}')),
    ('private_key', re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')),
    ('slack', re.compile(r'xox[baprs]-[0-9A-Za-z\-]{10,}')),
)
ARQUIVOS_PROIBIDOS = (
    '.env', 'auth.json', 'credentials.json', '.credentials.json',
    'id_rsa', 'id_ed25519', 'proxy-token.txt',
)
TESTES = ('tests/',)
PADRAO_TESTE = re.compile(r'^\s*(?:async\s+)?def (test_\w+)')
PADRAO_ASSERT = re.compile(r'^\s*assert\b')
PADRAO_SKIP = re.compile(r'pytest\.mark\.skip|pytest\.skip\(|@pytest\.mark\.skipif')


def _git(raiz: Path, *args: str, timeout: int = 60) -> tuple[int, str]:
    try:
        proc = subprocess.run(['git', *args], cwd=str(raiz), capture_output=True, text=True,
                              timeout=timeout, encoding='utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f'{type(exc).__name__}: {exc}'
    return proc.returncode, (proc.stdout or '') + (proc.stderr or '')


def resumo(raiz: Path, base: str = BASE_PADRAO) -> dict:
    _, commits = _git(raiz, 'rev-list', '--count', f'{base}..HEAD')
    _, arquivos = _git(raiz, 'diff', '--name-status', f'{base}...HEAD')
    _, estat = _git(raiz, 'diff', '--shortstat', f'{base}...HEAD')
    _, merges = _git(raiz, 'rev-list', '--merges', f'{base}..HEAD')
    _, head = _git(raiz, 'rev-parse', '--short', 'HEAD')
    linhas = [linha for linha in arquivos.splitlines() if linha.strip()]
    adicionados = [linha.split('\t', 1)[1] for linha in linhas
                   if linha.startswith(('A\t', 'M\t')) and '\t' in linha]
    removidos = [linha.split('\t', 1)[1] for linha in linhas if linha.startswith('D\t')]
    return {'base': base, 'head': head.strip(),
            'commits': int(commits.strip() or 0),
            'shortstat': estat.strip(),
            'files': len(linhas), 'added_or_modified': adicionados,
            'deleted_files': removidos,
            'merge_commits': [item.strip() for item in merges.splitlines() if item.strip()]}


def segredos(raiz: Path, base: str = BASE_PADRAO) -> dict:
    """Varre apenas as linhas ADICIONADAS no diff — ruído de história não interessa."""
    _, diff = _git(raiz, 'diff', f'{base}...HEAD', '--unified=0', timeout=180)
    achados = []
    arquivo = ''
    for linha in diff.splitlines():
        if linha.startswith('+++ b/'):
            arquivo = linha[6:]
            continue
        if not linha.startswith('+') or linha.startswith('+++'):
            continue
        texto = linha[1:]
        for nome, padrao in SEGREDOS:
            if padrao.search(texto):
                achados.append({'file': arquivo, 'kind': nome,
                                'sample': texto.strip()[:60]})
    proibidos = [item['file'] for item in achados
                 if Path(item['file']).name in ARQUIVOS_PROIBIDOS]
    return {'ok': not achados, 'findings': achados, 'forbidden_files': proibidos}


def testes_afrouxados(raiz: Path, base: str = BASE_PADRAO) -> dict:
    """Teste removido, skip novo ou assert apagado aparecem aqui."""
    _, diff = _git(raiz, 'diff', f'{base}...HEAD', '--unified=0', '--', *TESTES, timeout=180)
    removidos_teste, removidos_assert, skips_novos = [], [], []
    arquivo = ''
    for linha in diff.splitlines():
        if linha.startswith('+++ b/'):
            arquivo = linha[6:]
            continue
        if linha.startswith('---') or linha.startswith('+++'):
            continue
        if linha.startswith('-'):
            texto = linha[1:]
            achado = PADRAO_TESTE.match(texto)
            if achado:
                removidos_teste.append({'file': arquivo, 'test': achado.group(1)})
            elif PADRAO_ASSERT.match(texto):
                removidos_assert.append({'file': arquivo, 'line': texto.strip()[:80]})
        elif linha.startswith('+') and PADRAO_SKIP.search(linha):
            skips_novos.append({'file': arquivo, 'line': linha[1:].strip()[:80]})
    return {'test_functions_removed': removidos_teste,
            'asserts_removed': removidos_assert,
            'new_skips': skips_novos,
            'ok': not removidos_teste and not skips_novos}


def publicacao(raiz: Path) -> dict:
    _, tags = _git(raiz, 'tag', '--points-at', 'HEAD')
    _, branch = _git(raiz, 'rev-parse', '--abbrev-ref', 'HEAD')
    _, status = _git(raiz, 'status', '--porcelain')
    return {'branch': branch.strip(), 'tags_at_head': tags.split(),
            'dirty': bool(status.strip())}


def audit(raiz: Path | None = None, base: str = BASE_PADRAO) -> dict:
    raiz = Path(raiz or Path.cwd())
    dados = resumo(raiz, base)
    achados = segredos(raiz, base)
    testes = testes_afrouxados(raiz, base)
    estado = publicacao(raiz)
    riscos = []
    if achados['findings']:
        riscos.append(f"{len(achados['findings'])} possível(is) segredo(s) em linhas adicionadas")
    if achados['forbidden_files']:
        riscos.append('arquivo de credencial versionado: '
                      + ', '.join(sorted(set(achados['forbidden_files']))))
    if testes['test_functions_removed']:
        riscos.append(f"{len(testes['test_functions_removed'])} teste(s) removido(s)")
    if testes['new_skips']:
        riscos.append(f"{len(testes['new_skips'])} skip(s) novo(s)")
    if dados['merge_commits']:
        riscos.append(f"{len(dados['merge_commits'])} merge commit(s) na série")
    return {'ok': True, 'schema': SCHEMA, 'summary': dados, 'secrets': achados,
            'tests': testes, 'publication': estado, 'risks': riscos}


def as_lines(payload: dict) -> list[str]:
    s = payload['summary']
    linhas = [f"PR audit · {s['base']}...{s['head']} · {s['commits']} commit(s) · "
              f"{s['files']} arquivo(s) · {s['shortstat']}",
              f"branch: {payload['publication']['branch']} · "
              f"tags no HEAD: {payload['publication']['tags_at_head'] or 'nenhuma'} · "
              f"árvore limpa: {'não' if payload['publication']['dirty'] else 'sim'}",
              f"segredos em linhas adicionadas: {len(payload['secrets']['findings'])}",
              f"testes removidos: {len(payload['tests']['test_functions_removed'])} · "
              f"asserts removidos: {len(payload['tests']['asserts_removed'])} · "
              f"skips novos: {len(payload['tests']['new_skips'])}",
              'riscos: ' + ('; '.join(payload['risks']) if payload['risks'] else 'nenhum')]
    for achado in payload['secrets']['findings'][:10]:
        linhas.append(f"  segredo? {achado['file']} [{achado['kind']}] {achado['sample']}")
    for item in payload['tests']['test_functions_removed'][:10]:
        linhas.append(f"  teste removido: {item['file']}::{item['test']}")
    return linhas


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    payload = audit()
    if '--json' in argv:
        import json
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        for linha in as_lines(payload):
            print(linha)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
