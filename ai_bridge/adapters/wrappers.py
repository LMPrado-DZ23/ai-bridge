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


def resolve_launch(path: str | os.PathLike, *, which=shutil.which) -> Resolution:
    """Return a LaunchPlan for a native binary or a Windows shim.

    Native executables are plans with no extra args. Shims are parsed; the shim
    itself is never executed.
    """
    target = Path(path)
    if not target.is_file():
        return Resolution(None, 'rejected', 'executável não encontrado')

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
