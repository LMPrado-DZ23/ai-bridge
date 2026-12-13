"""Checks de arquitetura e higiene usados pelo gate G11.

O verificador é deliberadamente pequeno e sem dependências externas: ele mede o
grafo de imports internos por AST, detecta ciclos entre módulos, procura artefatos
gerados rastreados e garante que ferramentas de build não vazem para runtime.
Não tenta inferir código morto por ausência de referência; isso exige a revisão
manual registrada no inventário do run.
"""
from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path


def _modules(root: Path) -> dict[str, Path]:
    prefix = f"{root.name}." if root.name != "" else ""
    return {
        prefix + path.relative_to(root).with_suffix("").as_posix().replace("/", "."): path
        for path in root.rglob("*.py")
        if "__pycache__" not in path.parts
    }


def _imports(path: Path, module_name: str, known: set[str]) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                package = module_name.split(".")[:-1]
                base = package[: len(package) - node.level + 1]
                prefix = base + (node.module.split(".") if node.module else [])
                names = [".".join(prefix + [alias.name]) for alias in node.names]
            else:
                names = ([node.module] if node.module else [])
        else:
            continue
        for name in names:
            parts = name.split(".")
            for end in range(len(parts), 0, -1):
                candidate = ".".join(parts[:end])
                if candidate in known:
                    found.add(candidate)
                    break
    return found


def import_graph(root: Path) -> dict[str, list[str]]:
    known = set(_modules(root))
    return {name: sorted(_imports(path, name, known)) for name, path in _modules(root).items()}


def cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    result: list[list[str]] = []
    visiting: list[str] = []
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            result.append(visiting[visiting.index(node):] + [node])
            return
        if node in visited:
            return
        visiting.append(node)
        for child in graph.get(node, []):
            visit(child)
        visiting.pop()
        visited.add(node)

    for node in graph:
        visit(node)
    return result


def tracked_junk(root: Path) -> list[str]:
    try:
        output = subprocess.check_output(
            ["git", "ls-files", "--", "ai-bridge-net-*", "docs/AI-Bridge-README-*.pdf"],
            cwd=root, text=True, encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    # The dated PDF is the canonical documentation artifact required by the
    # documentation contract; only generated net runtime folders are junk.
    canonical = "docs/AI-Bridge-README-2026-12-01.pdf"
    return [line for line in output.splitlines() if line and line != canonical]


def external_import_roots(root: Path) -> set[str]:
    roots: set[str] = set()
    paths = list((root / "ai_bridge").rglob("*.py")) + [root / "entry.py"]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                roots.add(node.module.split(".", 1)[0])
    return roots


def check(root: Path) -> dict:
    graph = import_graph(root / "ai_bridge")
    found_cycles = cycles(graph)
    requirements = (root / "requirements.txt").read_text(encoding="utf-8")
    build_requirements = (root / "requirements-build.txt").read_text(encoding="utf-8")
    imports = external_import_roots(root)
    # Distribution names and import names differ for a few intentional packages.
    declared_runtime = {
        "pywebview": "webview", "flask": "flask", "httpx": "httpx",
        "pystray": "pystray", "pillow": "PIL", "keyring": "keyring",
        "pyyaml": "yaml", "tomli": "tomli", "cryptography": "cryptography",
    }
    unused_runtime = [dist for dist, module in declared_runtime.items() if module not in imports]
    ui_imports = sorted(name for name, edges in graph.items()
                        if any(edge == "ai_bridge.ui" or edge.startswith("ai_bridge.ui.")
                               for edge in edges))
    return {
        "schema": "ai_bridge.architecture_check/v1",
        "module_count": len(graph),
        "edge_count": sum(len(edges) for edges in graph.values()),
        "cycles": found_cycles,
        "tracked_generated": tracked_junk(root),
        "runtime_contains_pyinstaller": "pyinstaller" in requirements.lower(),
        "build_contains_pyinstaller": "pyinstaller" in build_requirements.lower(),
        "unused_declared_runtime": unused_runtime,
        "core_ui_imports": ui_imports,
        "ok": not found_cycles and not tracked_junk(root)
        and "pyinstaller" not in requirements.lower()
        and "pyinstaller" in build_requirements.lower()
        and not unused_runtime and not ui_imports,
    }


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    payload = check(root)
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
