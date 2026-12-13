"""Monta os artefatos da Release Candidate (sem publicar nada).

Uso:
    python scripts/build_release_candidate.py [--dist dist] [--out release]

O que ele faz:
* confere que os binários existem (não os constrói: `pyinstaller build.spec` e
  `pyinstaller build_cli.spec` são passos separados e explícitos);
* gera wheel + sdist a partir do pyproject;
* monta o pacote portátil Windows (zip com os dois executáveis, README, LICENSE);
* gera `SHA256SUMS.txt` de tudo que ele mesmo produziu;
* gera `sbom.cdx.json` (CycloneDX 1.5) com as dependências instaladas.

Nada é publicado: o script escreve apenas no diretório de saída escolhido.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FALLBACK = '0.0.0'


def _version() -> str:
    sys.path.insert(0, str(ROOT))
    try:
        from ai_bridge.version import APP_VERSION

        return APP_VERSION
    except Exception:  # noqa: BLE001 - versão é informativa aqui
        return VERSION_FALLBACK


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def build_packages(root: Path, out: Path) -> list[Path]:
    """wheel + sdist via `python -m build --no-isolation` (sem rede)."""
    target = out / 'packages'
    target.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [sys.executable, '-m', 'build', '--no-isolation', '--outdir', str(target), str(root)],
        capture_output=True, text=True)
    if completed.returncode != 0:
        raise SystemExit(f'build falhou:\n{completed.stdout[-1500:]}\n{completed.stderr[-1500:]}')
    return sorted(target.glob('*'))


def build_portable(root: Path, out: Path, version: str) -> Path:
    """Pacote portátil: dois executáveis + documentos, sem instalador."""
    dist = root / 'dist'
    gui_dir = dist / 'AI-Bridge'
    cli_dir = dist / 'ai-bridge-cli'
    legacy_gui = dist / 'AI-Bridge.exe'
    gui_source = gui_dir if (gui_dir / 'AI-Bridge.exe').is_file() else dist
    cli_source = cli_dir / 'ai-bridge-cli.exe' if (cli_dir / 'ai-bridge-cli.exe').is_file() else dist / 'ai-bridge-cli.exe'
    required = ['AI-Bridge.exe', 'ai-bridge-cli.exe']
    missing = [name for name in required
               if not ((gui_source / name).is_file() if name == 'AI-Bridge.exe'
                       else cli_source.is_file())]
    if missing:
        raise SystemExit(f'binários ausentes em dist/: {missing} — rode os pyinstaller antes')

    # Build de diagnóstico (console) já foi parar na mão do usuário uma vez: o
    # pacote não pode ser montado com executável extra em dist/.
    # O instalador pertence ao mesmo diretório de build, mas não deve ser
    # duplicado dentro do pacote portátil. Outros executáveis continuam sendo
    # rejeitados para evitar empacotar builds de diagnóstico por engano.
    allowed_release_sidecars = {'AI-Bridge-Setup.exe'}
    extra = sorted(item.name for item in dist.iterdir()
                   if item.is_file() and item.suffix.lower() == '.exe'
                   and item.name not in required
                   and item.name not in allowed_release_sidecars)
    if extra:
        raise SystemExit(f'executável inesperado em dist/: {extra} — remova antes de empacotar')

    folder = out / f'ai-bridge-{version}-portable-win64'
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    if gui_source == gui_dir:
        for path in gui_source.rglob('*'):
            if path.is_file():
                target = folder / path.relative_to(gui_source)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
    else:
        shutil.copy2(legacy_gui, folder / 'AI-Bridge.exe')
    shutil.copy2(cli_source, folder / 'ai-bridge-cli.exe')
    for doc in ('README.md', 'LICENSE', 'CHANGELOG.md'):
        if (root / doc).is_file():
            shutil.copy2(root / doc, folder / doc)
    (folder / 'COMO-USAR.txt').write_text(
        'AI Bridge - pacote portatil (Windows x64)\r\n'
        '\r\n'
        '1. Extraia esta pasta em qualquer lugar gravavel.\r\n'
        '2. AI-Bridge.exe        -> aplicativo (janela). Nao precisa instalar.\r\n'
        '3. ai-bridge-cli.exe    -> linha de comando (doctor, jobs, auth, mcp, plugin...).\r\n'
        '4. Configuracoes ficam em %USERPROFILE%\\.ai-bridge (nada e gravado na pasta).\r\n'
        '5. Para remover: apague esta pasta e, se quiser, %USERPROFILE%\\.ai-bridge.\r\n'
        '\r\n'
        '== AUTENTICACAO (obrigatoria) ==\r\n'
        'O proxy exige credencial de cliente; loopback nao e autorizacao.\r\n'
        'No primeiro start o token \'default\' e criado e gravado em\r\n'
        '  %USERPROFILE%\\.ai-bridge\\proxy-token.txt\r\n'
        'Para um token por cliente:\r\n'
        '  ai-bridge-cli.exe auth status\r\n'
        '  ai-bridge-cli.exe auth create claude-code --scope inference   (mostra UMA vez)\r\n'
        'Como cada cliente envia:\r\n'
        '  Claude Code   -> ANTHROPIC_API_KEY=<token>\r\n'
        '  Codex/OpenAI  -> OPENAI_API_KEY=<token>\r\n'
        '  UI/MCP        -> cabecalho X-Bridge-Token\r\n'
        'Sem token valido a resposta e 401 (ou 403 se faltar escopo).\r\n'
        '\r\n'
        '== RESULTADOS (opcional, R2) ==\r\n'
        'Guardar a saida das tarefas e opt-in e desligado por padrao:\r\n'
        '  ai-bridge-cli.exe results enable --on\r\n'
        'Criptografia em repouso; retencao e cota configuraveis; ver README.\r\n'
        '\r\n'
        '== JANELA NATIVA ==\r\n'
        'A janela precisa de .NET Desktop Runtime 8 e WebView2 Runtime. Sem eles o app\r\n'
        'cai para o modo navegador (127.0.0.1) e o motivo aparece em:\r\n'
        '  ai-bridge-cli.exe doctor   (campo desktop)\r\n'
        '\r\n'
        '== AINDA NAO PROVADO ==\r\n'
        'Execucao real de agente depende de politica + aprovacao e de host com home\r\n'
        'gravavel; o instalador NSIS e gerado separadamente em dist\\AI-Bridge-Setup.exe. '
        'Ver docs/RELEASE_CANDIDATE.md.\r\n'
        '\r\n'
        'Se o binario reclamar de diretorio temporario, rode com TEMP apontando para\r\n'
        'uma pasta gravavel (ver docs/engineering/TROUBLESHOOTING.md, item 5).\r\n',
        encoding='utf-8')

    archive = out / f'{folder.name}.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.rglob('*')):
            if path.is_file():
                bundle.write(path, path.relative_to(out).as_posix())
    shutil.rmtree(folder)
    return archive


def build_sbom(out: Path, version: str) -> Path:
    """CycloneDX 1.5 a partir dos metadados instalados (dados reais, sem rede)."""
    components = []
    for dist in metadata.distributions():
        name = dist.metadata.get('Name') or ''
        if not name:
            continue
        components.append({
            'type': 'library',
            'name': name,
            'version': dist.version,
            'purl': f'pkg:pypi/{name.lower()}@{dist.version}',
        })
    components.sort(key=lambda item: item['name'].lower())
    sbom = {
        'bomFormat': 'CycloneDX',
        'specVersion': '1.5',
        'version': 1,
        'metadata': {
            'component': {'type': 'application', 'name': 'dz23aibridge',
                          'version': version},
            'tools': [{'name': 'scripts/build_release_candidate.py'}],
        },
        'components': components,
    }
    target = out / 'sbom.cdx.json'
    target.write_text(json.dumps(sbom, indent=2, ensure_ascii=False), encoding='utf-8')
    return target


def write_checksums(out: Path) -> Path:
    lines = []
    for path in sorted(out.rglob('*')):
        if path.is_file() and path.name != 'SHA256SUMS.txt':
            lines.append(f'{_sha256(path)}  {path.relative_to(out).as_posix()}')
    target = out / 'SHA256SUMS.txt'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Monta artefatos da Release Candidate')
    parser.add_argument('--dist', default='dist', help='diretório com os executáveis')
    parser.add_argument('--out', default='release', help='diretório de saída dos artefatos')
    args = parser.parse_args(argv)

    root = Path(args.dist).resolve().parent if Path(args.dist).is_absolute() else ROOT
    out = (root / args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    version = _version()

    print(f'AI Bridge {version} -> {out}')
    packages = build_packages(root, out)
    print(f'  pacotes: {", ".join(p.name for p in packages)}')
    portable = build_portable(root, out, version)
    print(f'  portátil: {portable.name} ({portable.stat().st_size / (1 << 20):.1f} MB)')
    sbom = build_sbom(out, version)
    print(f'  sbom: {sbom.name} ({len(json.loads(sbom.read_text(encoding="utf-8"))["components"])} componentes)')
    sums = write_checksums(out)
    print(f'  checksums: {sums.name} ({len(sums.read_text(encoding="utf-8").splitlines())} arquivos)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
