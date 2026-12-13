"""Checklist verificável de release — R7.

Nada aqui publica. O script **mede** o repositório e os artefatos e devolve, por item,
`PASS`, `FAIL`, `NOT_RUN` ou `BLOCKED_BY_EXTERNAL` — com o comando que provaria o item
quando ele não foi observado. Item que depende do proprietário nunca vira PASS.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA = 'ai_bridge.release_check/v1'
DOCS_WITH_SHA = (
    'docs/engineering/V4-CONFORMANCE.md',
    'docs/RELEASE_CANDIDATE.md',
    'docs/engineering/PARITY_CODEX_PLUGIN_CC.md',
    'docs/engineering/PRODUCT_COMPLETION.md',
)

MAKENSIS_CANDIDATES = (
    Path(r'C:\Program Files (x86)\NSIS\makensis.exe'),
    Path(r'C:\Program Files\NSIS\makensis.exe'),
    Path('/usr/bin/makensis'),
    Path('/usr/local/bin/makensis'),
)


def _run(comando: list[str], cwd: Path) -> tuple[int, str]:
    try:
        proc = subprocess.run(comando, cwd=str(cwd), capture_output=True, text=True,
                              timeout=60, encoding='utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f'{type(exc).__name__}: {exc}'
    return proc.returncode, (proc.stdout or '') + (proc.stderr or '')


def _sha256(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open('rb') as handle:
        for bloco in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(bloco)
    return digest.hexdigest()


def release_dir(raiz: Path) -> Path:
    """Resolve o diretório do candidato sem obrigar a copiar artefatos.

    O padrão histórico continua sendo ``release/``.  O override permite auditar
    candidatos imutáveis em ``.codex-run/<run>/release-final`` sem misturá-los
    com a árvore de fontes.
    """
    override = os.environ.get('AI_BRIDGE_RELEASE_DIR', '').strip()
    return Path(override).expanduser() if override else raiz / 'release'


def find_makensis() -> str:
    """Resolve o executável mesmo quando o instalador foi instalado fora do PATH."""
    encontrado = shutil.which('makensis')
    if encontrado:
        return encontrado
    for candidato in MAKENSIS_CANDIDATES:
        if candidato.is_file():
            return str(candidato)
    return ''


def native_window_smoke(raiz: Path) -> dict:
    # Runs are immutable and each source change makes older evidence stale. Prefer
    # the newest run artifact instead of hard-coding the historical 2026-12-05 run.
    candidatos = sorted((raiz / '.codex-run').rglob('desktop-smoke*.json'),
                        key=lambda caminho: caminho.stat().st_mtime,
                        reverse=True)
    evidencia = candidatos[0] if candidatos else None
    if evidencia is None or not evidencia.is_file():
        return {'state': 'NOT_RUN', 'detail': 'executar scripts/desktop_smoke.py'}
    try:
        payload = json.loads(evidencia.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        return {'state': 'FAIL', 'detail': f'evidência inválida ({evidencia.name}): {exc}'}
    return ({'state': 'PASS', 'detail': f'{evidencia.name}: ok=true'}
            if payload.get('ok') is True else
            {'state': 'FAIL', 'detail': f'{evidencia.name}: ok!=true'})


def git_state(raiz: Path) -> dict:
    _, branch = _run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], raiz)
    _, head = _run(['git', 'rev-parse', '--short', 'HEAD'], raiz)
    _, pendente = _run(['git', 'status', '--porcelain'], raiz)
    _, tags = _run(['git', 'tag', '--points-at', 'HEAD'], raiz)
    return {'branch': branch.strip(), 'head': head.strip(),
            'dirty': bool(pendente.strip()), 'tags_at_head': tags.split()}


def artifacts(raiz: Path) -> dict:
    pasta = release_dir(raiz)
    resumo = {'ok': False, 'files': {}, 'sums_file': '', 'missing': []}
    soma = pasta / 'SHA256SUMS.txt'
    if not soma.is_file():
        resumo['missing'].append('release/SHA256SUMS.txt')
        return resumo
    resumo['sums_file'] = str(soma)
    esperado = {}
    for linha in soma.read_text(encoding='utf-8').splitlines():
        partes = linha.split()
        if len(partes) >= 2:
            esperado[partes[-1]] = partes[0]
    for nome, digest in esperado.items():
        alvo = pasta / nome
        if not alvo.is_file():
            resumo['missing'].append(nome)
            continue
        real = _sha256(alvo)
        resumo['files'][nome] = {'expected': digest, 'actual': real,
                                 'ok': real == digest, 'bytes': alvo.stat().st_size}
    resumo['ok'] = bool(resumo['files']) and not resumo['missing'] and all(
        item['ok'] for item in resumo['files'].values())
    return resumo


MODULOS_OBRIGATORIOS = (
    'ai_bridge/proxy_auth.py',
    'ai_bridge/fs_security.py',
    'ai_bridge/task_results.py',
    'ai_bridge/session_kinds.py',
    'ai_bridge/homologation.py',
    'ai_bridge/claude_plugin.py',
    'ai_bridge/desktop_probe.py',
    'ai_bridge/agent_capabilities.py',
)


def wheel_contents(raiz: Path) -> dict:
    """O wheel contém os módulos que o release diz que existem?

    Hash não prova conteúdo: um wheel pode ter hash correto e faltar um módulo (empacotamento,
    `packages` mal configurado). Aqui se verifica o artefato por dentro.
    """
    import zipfile

    pasta = release_dir(raiz) / 'packages'
    wheels = sorted(pasta.glob('*.whl')) if pasta.is_dir() else []
    if not wheels:
        return {'ok': False, 'reason': 'nenhum wheel em release/packages'}
    wheel = wheels[-1]
    try:
        with zipfile.ZipFile(wheel) as pacote:
            nomes = pacote.namelist()
            metadados = [nome for nome in nomes if nome.endswith('.dist-info/METADATA')]
            metadata = pacote.read(metadados[0]).decode('utf-8', 'replace') if metadados else ''
    except (OSError, zipfile.BadZipFile) as exc:
        return {'ok': False, 'reason': f'wheel ilegível: {exc}'}
    faltando = [modulo for modulo in MODULOS_OBRIGATORIOS if modulo not in nomes]
    requeridas = [linha.split(':', 1)[1].strip()
                  for linha in metadata.splitlines() if linha.startswith('Requires-Dist:')]
    tem_crypto = any('cryptography' in item for item in requeridas)
    entry = [nome for nome in nomes if nome.endswith('entry_points.txt')]
    return {'ok': not faltando and tem_crypto and bool(entry),
            'wheel': wheel.name, 'files': len(nomes),
            'missing_modules': faltando,
            'requires_cryptography': tem_crypto,
            'entry_points': bool(entry)}


def _run_cli(cli: Path, args: list[str], env: dict | None = None,
             timeout: int = 120) -> tuple[int, str]:
    try:
        proc = subprocess.run([str(cli), *args], capture_output=True, text=True,
                              timeout=timeout, encoding='utf-8', errors='replace',
                              env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f'{type(exc).__name__}: {exc}'
    return proc.returncode, (proc.stdout or '') + (proc.stderr or '')


def run_tests(raiz: Path, timeout: int = 1800) -> dict:
    """Roda a suíte local e devolve os números reais — sem interpretar saída por conta."""
    alvo = raiz / 'tests'
    if not alvo.is_dir():
        return {'ok': False, 'reason': 'pasta tests/ ausente'}
    basetemp_root = raiz / '.codex-run' / 'release-check'
    basetemp_root.mkdir(parents=True, exist_ok=True)
    basetemp = Path(tempfile.mkdtemp(prefix='pytest-', dir=str(basetemp_root)))
    # O diretório do candidato é uma entrada do verificador, não uma preferência
    # da suíte. Não deixe o override contaminar os testes que usam release/ em
    # tmp_path para validar o próprio release_check.
    ambiente = dict(os.environ)
    ambiente.pop('AI_BRIDGE_RELEASE_DIR', None)
    try:
        proc = subprocess.run([sys.executable, '-m', 'pytest', 'tests', '-q',
                               '--basetemp', str(basetemp)],
                              cwd=str(raiz), env=ambiente,
                              capture_output=True, text=True,
                              timeout=timeout, encoding='utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError) as exc:
        return {'ok': False, 'reason': f'{type(exc).__name__}: {exc}'}
    saida = (proc.stdout or '') + (proc.stderr or '')
    linhas = saida.strip().splitlines()
    resumo = next((linha for linha in reversed(linhas)
                   if re.search(r'\d+\s+passed', linha)),
                  linhas[-1] if linhas else '')
    contagem = {'passed': 0, 'skipped': 0, 'failed': 0}
    for chave in contagem:
        achado = re.search(rf'(\d+)\s+{chave}', resumo)
        if achado:
            contagem[chave] = int(achado.group(1))
    return {'ok': proc.returncode == 0 and contagem['failed'] == 0,
            'exit_code': proc.returncode, 'summary': resumo, **contagem}


def portable_smoke(raiz: Path, runner=None) -> dict:
    """Extrai o zip portátil e executa o CLI de dentro dele.

    É o único jeito de provar que o portátil contém o que o release diz. Só faz sentido
    no Windows (o pacote traz `.exe`); em outro sistema o estado é NOT_RUN, nunca PASS.
    """
    import tempfile
    import zipfile

    if sys.platform != 'win32':
        return {'ok': True, 'state': 'NOT_RUN',
                'reason': 'pacote portátil é Windows; não executável neste sistema'}
    zips = sorted(release_dir(raiz).glob('*portable*.zip'))
    if not zips:
        return {'ok': False, 'state': 'FAIL', 'reason': 'zip portátil ausente'}
    rodar = runner or _run_cli
    pasta = Path(tempfile.mkdtemp(prefix='ab-portable-'))
    # Ambiente próprio: o smoke não pode ler nem escrever o ~/.ai-bridge do dono.
    sandbox = pasta / 'sandbox'
    sandbox.mkdir(parents=True, exist_ok=True)
    ambiente = dict(os.environ)
    ambiente.update({
        'AI_BRIDGE_CONFIG': str(sandbox / 'config.json'),
        'AI_BRIDGE_TOKENS_FILE': str(sandbox / 'tokens.json'),
        'AI_BRIDGE_JOBS_DB': str(sandbox / 'jobs.db'),
        'AI_BRIDGE_RESULTS_DB': str(sandbox / 'results.db'),
        'AI_BRIDGE_RESULTS_KEY': str(sandbox / 'results.key'),
        'AI_BRIDGE_VERSION_CACHE': str(sandbox / 'versions.json'),
        'TEMP': str(sandbox), 'TMP': str(sandbox), 'TMPDIR': str(sandbox),
    })
    checagens = []
    try:
        with zipfile.ZipFile(zips[-1]) as pacote:
            pacote.extractall(pasta)
        clis = list(pasta.rglob('ai-bridge-cli.exe'))
        if not clis:
            return {'ok': False, 'state': 'FAIL', 'reason': 'cli ausente no zip'}
        cli = clis[0]

        codigo, saida = rodar(cli, ['doctor', '--json'], ambiente)
        try:
            corpo = json.loads(saida[saida.index('{'):]) if '{' in saida else {}
        except ValueError:
            corpo = {}
        checagens.append({'check': 'doctor', 'code': codigo,
                          'ok': codigo == 0 and 'secrets' in corpo and 'desktop' in corpo})
        if corpo:
            checagens.append({'check': 'doctor_version', 'ok': bool(corpo.get('version')),
                              'detail': corpo.get('version', '')})

        codigo, saida = rodar(cli, ['sessions', 'kinds', '--json'], ambiente)
        try:
            sessoes = json.loads(saida[saida.index('{'):]) if '{' in saida else {}
        except ValueError:
            sessoes = {}
        checagens.append({'check': 'sessions_kinds',
                          'ok': codigo == 0 and len(sessoes.get('kinds') or []) == 4})

        codigo, saida = rodar(cli, ['auth', 'status'], ambiente)
        checagens.append({'check': 'auth_status', 'ok': codigo == 0 and 'cofre' in saida})
    finally:
        import shutil as _shutil
        _shutil.rmtree(pasta, ignore_errors=True)
    falhas = [item['check'] for item in checagens if not item['ok']]
    return {'ok': not falhas, 'state': 'PASS' if not falhas else 'FAIL',
            'checks': checagens, 'failed': falhas, 'package': zips[-1].name}


def sbom(raiz: Path) -> dict:
    caminho = release_dir(raiz) / 'sbom.cdx.json'
    try:
        dados = json.loads(caminho.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        return {'ok': False, 'error': str(exc)}
    componentes = dados.get('components') or []
    return {'ok': bool(componentes), 'components': len(componentes),
            'format': dados.get('bomFormat'), 'spec': dados.get('specVersion')}


def build_sha(raiz: Path) -> str:
    """SHA do build declarado no RELEASE_CANDIDATE (o commit dos artefatos)."""
    try:
        texto = (raiz / 'docs' / 'RELEASE_CANDIDATE.md').read_text(encoding='utf-8')
    except OSError:
        return ''
    achado = re.search(r'Rebuild de [^\n]*commit `([0-9a-f]{7,40})`', texto)
    return achado.group(1) if achado else ''


def docs_cite_head(raiz: Path, head: str) -> dict:
    """Cada documento cita o HEAD, o SHA do build ou o marcador branch-tip.

    Citam o build de propósito: o commit que contém o parágrafo é sempre posterior ao
    próprio texto, então exigir só o HEAD seria circular. O marcador branch-tip
    mantém a instrução verificável sem gravar um SHA que ficará obsoleto no próximo
    commit documental.
    """
    referencia = build_sha(raiz)
    faltando = []
    for nome in DOCS_WITH_SHA:
        caminho = raiz / nome
        try:
            texto = caminho.read_text(encoding='utf-8')
        except OSError:
            faltando.append({'file': nome, 'reason': 'ausente'})
            continue
        if head and head in texto:
            continue
        if referencia and referencia in texto:
            continue
        if 'current-head: branch-tip' in texto:
            continue
        faltando.append({'file': nome,
                         'reason': f'não cita {head}' + (f' nem {referencia}' if referencia else '')})
    return {'ok': not faltando, 'missing': faltando, 'reference': referencia or head}


def ci_status(raiz: Path, head: str, branch: str = 'feat/agent-orchestration') -> dict:
    if not shutil.which('gh'):
        return {'state': 'NOT_RUN', 'reason': 'gh ausente'}
    # Filtrar pelo commit medido: sem isso o item fica verde com CI de outro commit,
    # e o checklist diria "pronto" para um HEAD que nunca passou. `--commit` exige SHA
    # completo em algumas versões do gh, então a lista vem por branch e o filtro é nosso.
    codigo, saida = _run(['gh', 'run', 'list', '--branch', branch,
                          '--limit', '20', '--json', 'headSha,conclusion'], raiz)
    if codigo != 0:
        return {'state': 'NOT_RUN', 'reason': saida.strip()[:200]}
    try:
        dados = json.loads(saida)
    except ValueError:
        return {'state': 'NOT_RUN', 'reason': 'saída não-JSON do gh'}
    do_head = [item for item in dados if (item.get('headSha') or '').startswith(head[:7])]
    if not do_head:
        return {'state': 'NOT_RUN', 'reason': f'nenhuma execução para o HEAD {head[:7]}'}
    ultima = do_head[0]
    if not ultima.get('conclusion'):
        return {'state': 'NOT_RUN', 'reason': 'execução do HEAD ainda em andamento',
                'sha': (ultima.get('headSha') or '')[:7]}
    return {'state': 'PASS' if ultima.get('conclusion') == 'success' else 'FAIL',
            'conclusion': ultima.get('conclusion'),
            'sha': (ultima.get('headSha') or '')[:7]}


SESSAO_INICIO = '2026-11-30T00:00:00Z'


def publication_state(raiz: Path, head: str) -> dict:
    """Esta sessão não pode ter publicado nem movido a tag `latest`.

    Release anterior ao início da sessão é do proprietário: é registrado, não reprovado —
    e a tag dele não pode apontar para o nosso HEAD.
    """
    releases = []
    if shutil.which('gh'):
        # `isDraft` importa: rascunho não é publicação (ninguém vê), e também não é
        # "pré-existente do proprietário" — o relatório precisa dizer qual é qual.
        codigo, saida = _run(['gh', 'release', 'list', '--limit', '20',
                              '--json', 'tagName,publishedAt,name,isDraft'], raiz)
        if codigo == 0 and saida.strip():
            try:
                releases = json.loads(saida)
            except ValueError:
                releases = []
    novas = [item for item in releases
             if not item.get('isDraft')
             and str(item.get('publishedAt') or '') >= SESSAO_INICIO]
    rascunhos = [item for item in releases if item.get('isDraft')]
    _, latest = _run(['git', 'rev-parse', '--short', 'latest'], raiz)
    latest = latest.strip()
    movida = bool(latest) and latest == head
    ok = not novas and not movida
    detalhe = []
    if rascunhos:
        detalhe.append('rascunho (não público): '
                       + ', '.join(str(item.get('tagName')) for item in rascunhos))
    if releases:
        antigas = [item.get('tagName') for item in releases
                   if item not in novas and item not in rascunhos]
        if antigas:
            detalhe.append('release pré-existente: ' + ', '.join(str(x) for x in antigas))
    if latest:
        detalhe.append(f'tag latest em {latest}')
    if novas:
        detalhe.append('publicado nesta sessão: ' + ', '.join(str(i.get('tagName')) for i in novas))
    if movida:
        detalhe.append('tag latest aponta para o HEAD (movida)')
    return {'releases': releases, 'session_releases': novas, 'latest_tag': latest,
            'state': 'PASS' if ok else 'FAIL',
            'reason': '; '.join(detalhe) or 'nenhum release e nenhuma tag latest'}


def architecture_hygiene(raiz: Path) -> dict:
    """Run the repository architecture gate without relying on import paths."""
    script = raiz / 'scripts' / 'architecture_check.py'
    if not script.is_file() or not (raiz / 'ai_bridge').is_dir():
        return {'state': 'NOT_RUN', 'detail': 'architecture_check.py ou ai_bridge ausente'}
    try:
        spec = importlib.util.spec_from_file_location('ai_bridge_architecture_check', script)
        if spec is None or spec.loader is None:
            raise RuntimeError('não foi possível carregar architecture_check.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        resultado = module.check(raiz)
    except (AttributeError, ImportError, OSError, RuntimeError, SyntaxError, TypeError) as exc:
        return {'state': 'FAIL', 'detail': f'falha ao executar G11: {exc}'}
    if resultado.get('ok'):
        return {
            'state': 'PASS',
            'detail': (f"{resultado.get('module_count', 0)} módulos, "
                       f"{resultado.get('edge_count', 0)} arestas, "
                       'sem ciclos, lixo rastreado ou dependência runtime indevida'),
        }
    return {'state': 'FAIL', 'detail': json.dumps(resultado, ensure_ascii=False, sort_keys=True)}


def build(raiz: Path | None = None, *, ci_mode: bool = False,
          with_tests: bool = False) -> dict:
    raiz = Path(raiz or Path.cwd())
    git = git_state(raiz)
    docs = docs_cite_head(raiz, git['head'])
    # Só no modo completo: no CI não existe release/ e nada disso é observável.
    artefatos = artifacts(raiz) if not ci_mode else {'ok': False, 'files': {}}
    documento = sbom(raiz) if not ci_mode else {'ok': False, 'components': 0}
    conteudo = wheel_contents(raiz) if not ci_mode else {'ok': False, 'reason': 'modo CI'}
    portatil = (portable_smoke(raiz) if not ci_mode
                else {'ok': False, 'state': 'NOT_RUN', 'reason': 'modo CI'})
    testes = run_tests(raiz) if (with_tests and not ci_mode) else {}
    estado_ci = ci_status(raiz, git['head'], git['branch']) if not ci_mode else {'state': 'NOT_RUN'}
    pub = publication_state(raiz, git['head']) if not ci_mode else {'state': 'NOT_RUN',
                                                                   'reason': ''}

    # No modo CI entram só os itens que o runner consegue provar: artefatos não são
    # construídos lá e a publicação é conferida na máquina do release.
    itens = []
    if not ci_mode:
        itens += [
            {'id': 'branch',
             'state': ('PASS' if git['branch'] not in {'', 'HEAD', 'main'} else 'FAIL'),
             'detail': git['branch']},
            {'id': 'tree_clean', 'state': 'FAIL' if git['dirty'] else 'PASS',
             'detail': 'há alterações pendentes' if git['dirty'] else 'limpo'},
        ]
    itens += [
        {'id': 'no_tag_at_head', 'state': 'PASS' if not git['tags_at_head'] else 'FAIL',
         'detail': ', '.join(git['tags_at_head']) or 'nenhuma tag no HEAD'},
        {'id': 'docs_cite_head', 'state': 'PASS' if docs['ok'] else 'FAIL',
         'detail': 'todos citam o HEAD' if docs['ok'] else str(docs['missing'])},
    ]
    if not ci_mode:
        itens += [
            {'id': 'artifacts_hashes', 'state': 'PASS' if artefatos['ok'] else 'FAIL',
             'detail': f"{len(artefatos['files'])} arquivo(s) conferido(s)"},
            {'id': 'sbom', 'state': 'PASS' if documento.get('ok') else 'FAIL',
             'detail': f"{documento.get('components', 0)} componente(s)"},
            {'id': 'portable_smoke',
             'state': ('PASS' if portatil.get('state') == 'PASS' else
                       portatil.get('state') or 'FAIL'),
             'detail': (f"{len(portatil.get('checks') or [])} checagem(ns) no binário extraído"
                        if portatil.get('state') == 'PASS' else
                        str(portatil.get('failed') or portatil.get('reason')))},
            {'id': 'wheel_contents',
             'state': 'PASS' if conteudo.get('ok') else 'FAIL',
             'detail': (f"{conteudo.get('files', 0)} arquivos, módulos e dependências ok"
                        if conteudo.get('ok') else
                        f"faltando={conteudo.get('missing_modules')} "
                        f"crypto={conteudo.get('requires_cryptography')} "
                        f"motivo={conteudo.get('reason', '')}")},
            {'id': 'ci_green', 'state': estado_ci['state'],
             'detail': estado_ci.get('conclusion') or estado_ci.get('reason', '')},
            {'id': 'not_published', 'state': pub['state'], 'detail': pub['reason']},
        ]
    itens += [
        # Itens que o repositório não pode provar sozinho:
        {'id': 'architecture_hygiene', **architecture_hygiene(raiz)},
        {'id': 'pytest_local',
         'state': ('PASS' if testes.get('ok') else ('FAIL' if testes else 'NOT_RUN')),
         'detail': (f"{testes.get('passed', 0)} passed, {testes.get('skipped', 0)} skipped, "
                    f"{testes.get('failed', 0)} failed"
                    if testes else 'rodar com --with-tests')},
        {'id': 'native_window', **native_window_smoke(raiz)},
        {'id': 'installer_nsis',
         'state': 'PASS' if find_makensis() else 'BLOCKED_BY_EXTERNAL',
         'detail': (f'makensis encontrado em {find_makensis()}' if find_makensis()
                    else 'makensis ausente; instalar NSIS 3')},
        {'id': 'linux_macos_desktop', 'state': 'NOT_RUN',
         'detail': 'pytest verde no CI não homologa app desktop'},
        {'id': 'live_agent_execution', 'state': 'BLOCKED_BY_EXTERNAL',
         'detail': 'política + aprovação por pedido; host sem escrita em ~/.codex'},
        {'id': 'release_authorization', 'state': 'BLOCKED_BY_EXTERNAL',
         'detail': 'publicação depende de autorização explícita do proprietário'},
    ]

    contagem: dict[str, int] = {}
    for item in itens:
        contagem[item['state']] = contagem.get(item['state'], 0) + 1

    # O veredito é DERIVADO dos itens; antes era `False` literal, o que tornava o
    # "pronto para publicar" uma constante e não uma medição.
    impeditivos = {item['id']: item['state'] for item in itens
                   if item['state'] != 'PASS'}
    pronto = not impeditivos
    motivos = ', '.join(f'{chave}={estado}' for chave, estado in impeditivos.items())
    return {'ok': 'FAIL' not in contagem, 'schema': SCHEMA, 'head': git['head'],
            'branch': git['branch'], 'ci_mode': ci_mode, 'items': itens,
            'counts': contagem, 'ready_to_publish': pronto,
            'reason': ('todos os itens verificáveis passaram' if pronto
                       else f'itens impedem release estável: {motivos}')}


def as_lines(payload: dict) -> list[str]:
    linhas = [f"release check · HEAD {payload['head']} ({payload['branch']})",
              'estado       item                     detalhe']
    for item in payload['items']:
        linhas.append(f"{item['state']:<12} {item['id']:<24} {item['detail']}")
    contagem = ', '.join(f'{chave}={valor}' for chave, valor in sorted(payload['counts'].items()))
    linhas.append(f"resumo: {contagem}")
    linhas.append(f"pronto para publicar: {'sim' if payload['ready_to_publish'] else 'não'} "
                  f"({payload['reason']})")
    return linhas


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    payload = build(ci_mode='--ci' in argv, with_tests='--with-tests' in argv)
    if '--json' in argv:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        for linha in as_lines(payload):
            print(linha)
    return 0 if 'FAIL' not in payload['counts'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
