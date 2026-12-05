"""Resolução segura de lançadores no Windows (F2).

Problema real: `npm` instala CLIs como `codex.cmd` / `claude.ps1`. Executá-los
obrigaria a passar por `cmd.exe`/PowerShell, reabrindo injeção de comando. A
estratégia aqui é **nunca executar o shim**: lê-lo como texto, extrair o script
JavaScript de destino e lançar `node <script>` diretamente.

Garantias:

* o shim é lido, nunca executado (limite de 64 KB);
* o destino precisa terminar em `.js`/`.mjs`/`.cjs`, existir e ficar **dentro**
  do diretório do shim (bloqueia `..`, caminho absoluto alheio e symlink óbvio
  por canonicalização);
* destinos ambíguos (mais de um script) são recusados em vez de adivinhados;
* `node` precisa existir; sem ele a recusa é explícita;
* nenhuma string de comando é montada — devolvemos `argv` como tupla.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from .contract import VIA_NATIVE, VIA_NODE, LaunchPlan, Resolution

MAX_SHIM_BYTES = 64_000
SCRIPT_SUFFIXES = ('.js', '.mjs', '.cjs')
NATIVE_SUFFIXES = ('.exe', '.com')
SHIM_SUFFIXES = ('.cmd', '.bat', '.ps1')
# O próprio shim do npm cita `%dp0%\node.exe`; esse não é o alvo da CLI.
_NOT_A_TARGET = ('node.exe',)

# `%dp0%\node_modules\...\cli.js` | `$basedir/node_modules/.../cli.js`
# | `%dp0%\node_modules\...\bin\cli.exe`
_TARGET_RE = re.compile(
    r'(?P<token>(?:%[^%\s]+%|\$[A-Za-z_{][A-Za-z0-9_{}]*)?'
    r'[^\s"\'<>|]*?\.(?:js|mjs|cjs|exe|com))',
    re.IGNORECASE,
)
_VAR_PREFIXES = ('%dp0%', '%~dp0', '$basedir', '${basedir}')
_VERSIONED_CURSOR_DIR = re.compile(
    r'^\d{4}\.\d{1,2}\.\d{1,2}(?:-\d{2}-\d{2}-\d{2})?-[a-f0-9]+$',
    re.IGNORECASE,
)


def is_shim(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() in SHIM_SUFFIXES


def _read_shim(path: Path) -> str:
    try:
        size = path.stat().st_size
    except OSError:
        return ''
    if size > MAX_SHIM_BYTES:
        return ''
    try:
        return path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''


def _expand(token: str, shim_dir: Path) -> str:
    """Troca a variável do shim pelo diretório real e normaliza separadores."""
    lowered = token.lower()
    for prefix in _VAR_PREFIXES:
        if lowered.startswith(prefix):
            rest = token[len(prefix):]
            # %dp0% já inclui a barra final; $basedir não.
            if prefix.lower() in ('%dp0%', '%~dp0'):
                rest = rest.lstrip('\\/')
            rest = rest.replace('\\', os.sep).replace('/', os.sep)
            return str(shim_dir) + os.sep + rest.lstrip(os.sep)
    return token.replace('\\', os.sep).replace('/', os.sep)


def _inside(root: Path, candidate: Path) -> bool:
    try:
        resolved = candidate.resolve(strict=True)
        root_resolved = root.resolve(strict=True)
    except OSError:
        return False
    try:
        return os.path.commonpath([str(root_resolved), str(resolved)]) == str(root_resolved)
    except ValueError:
        return False


def _resolve_cursor_versioned_launcher(target: Path, *, which=shutil.which) -> Resolution | None:
    """Resolve Cursor's signed, versioned PowerShell launcher without running it.

    The Windows Cursor package ships ``cursor-agent.cmd`` → ``cursor-agent.ps1``;
    the PowerShell file computes ``versions/<build>/node.exe`` and ``index.js`` at
    runtime, so the generic static shim parser cannot see its destination.  We
    reproduce only that safe path selection: fixed sibling directory, strict build
    name, regular files, and canonical containment under the installation root.
    """
    name = target.name.lower()
    if name not in {'cursor-agent.cmd', 'cursor-agent.ps1'}:
        return None
    ps1 = target.with_suffix('.ps1')
    if not ps1.is_file():
        return None
    text = _read_shim(ps1).lower()
    if '$scriptpath' not in text or '\\versions' not in text or 'index.js' not in text:
        return None
    root = target.parent
    versions = root / 'versions'
    if not versions.is_dir() or not _inside(root, versions):
        return None
    candidates = sorted(
        (item for item in versions.iterdir()
         if item.is_dir() and _VERSIONED_CURSOR_DIR.fullmatch(item.name)),
        key=lambda item: item.name,
        reverse=True,
    )
    for version in candidates:
        node = version / 'node.exe'
        script = version / 'index.js'
        if not (node.is_file() and script.is_file()):
            continue
        if not (_inside(root, node) and _inside(root, script)):
            continue
        return Resolution(
            LaunchPlan(executable=str(node.resolve()),
                       extra_args=(str(script.resolve()),),
                       via=VIA_NODE,
                       script=str(script.resolve()),
                       warnings=('Cursor versioned launcher resolved without shell',)),
            VIA_NODE,
        )
    return Resolution(None, 'rejected', 'launcher Cursor versionado sem node/index válidos')
def resolve_launch(path: str | os.PathLike, *, which=shutil.which) -> Resolution:
    """Return a LaunchPlan for a native binary or a Windows shim.

    Native executables are plans with no extra args. Shims are parsed; the shim
    itself is never executed.
    """
    target = Path(path)
    if not target.is_file():
        return Resolution(None, 'rejected', 'executável não encontrado')

    cursor_resolution = _resolve_cursor_versioned_launcher(target, which=which)
    if cursor_resolution is not None:
        return cursor_resolution

    if not is_shim(target):
        return Resolution(LaunchPlan(executable=str(target), via=VIA_NATIVE), VIA_NATIVE)

    text = _read_shim(target)
    if not text:
        return Resolution(None, 'rejected', 'shim ilegível, vazio ou grande demais')

    shim_dir = target.parent
    candidates = []
    for match in _TARGET_RE.finditer(text):
        expanded = _expand(match.group('token'), shim_dir)
        # Só conta como destino o que é um caminho real e existente: o shim
        # também menciona `.JS` em manipulação de PATHEXT, que não é script.
        if os.sep not in expanded and '/' not in expanded:
            continue
        candidate = Path(expanded)
        if not candidate.is_absolute():
            candidate = shim_dir / candidate      # relativo ao shim, nunca ao CWD
        if not candidate.is_file():
            continue
        if candidate.name.lower() in _NOT_A_TARGET:
            continue
        if str(candidate) not in candidates:
            candidates.append(str(candidate))

    scripts = [c for c in candidates if Path(c).suffix.lower() in SCRIPT_SUFFIXES]
    natives = [c for c in candidates if Path(c).suffix.lower() in NATIVE_SUFFIXES]

    # Preferência: script JS (roda com node) e, na ausência, um executável
    # nativo embutido no pacote — como o `claude.exe` da CLI da Anthropic.
    if scripts:
        chosen, kind = scripts, 'script'
    elif natives:
        chosen, kind = natives, 'native'
    else:
        return Resolution(None, 'rejected',
                          'shim de shell sem destino executável identificável; '
                          'instale a CLI nativa')

    if len(chosen) > 1:
        return Resolution(None, 'rejected',
                          'shim ambíguo (mais de um destino); recusado por segurança')

    destination = Path(chosen[0])
    if not _inside(shim_dir, destination):
        return Resolution(None, 'rejected', 'destino do shim fora do diretório do shim')

    if kind == 'native':
        plan = LaunchPlan(executable=str(destination.resolve()), via=VIA_NATIVE,
                          script='')
        return Resolution(plan, VIA_NATIVE)

    script = destination
    node = which('node')
    if not node:
        local_node = shim_dir / 'node.exe'
        if local_node.is_file():
            node = str(local_node)
        else:
            return Resolution(None, 'rejected',
                              'shim usa node, que não está no PATH; instale o Node.js')

    plan = LaunchPlan(executable=str(node),
                      extra_args=(str(script.resolve()),),
                      via=VIA_NODE,
                      script=str(script.resolve()))
    return Resolution(plan, VIA_NODE)
