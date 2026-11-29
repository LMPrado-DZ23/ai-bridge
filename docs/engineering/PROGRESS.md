# PROGRESS — checkpoint do ciclo A/UX0

Última atualização: 2026-11-29 (sessão única, máquina Windows 11, Python 3.12.10).

## Identificação

| Campo | Valor |
|---|---|
| Ciclo / fase | **A/UX0** (F0 + F1 + descoberta desktop read-only) |
| Branch | `feat/agent-orchestration` |
| PR | [#2](https://github.com/LMPrado-DZ23/ai-bridge/pull/2) — draft, `MERGEABLE` |
| HEAD remoto | `5477b09` |
| Commits desta sessão | `a1e1080` (registry), `84ef0fe` (hardening), `5477b09` (UI + A1) |
| Base | `d340341` (HEAD anterior da branch) |
| CI | run [46316863370](https://github.com/LMPrado-DZ23/ai-bridge/actions/runs/46316863370) — **lint pass, test pass, conclusion success** |

## Comandos e resultados

| Comando | Exit | Resultado |
|---|---|---|
| `python -m pytest tests -q` (main/ZIP) | 0 | 227 passed |
| `python -m pytest tests -q` (branch `d340341`) | 0 | 235 passed |
| `python -m pytest tests -q` (final) | 0 | **305 passed** em 13,6 s |
| `pytest --cov=agent_registry --cov=agents --cov=agent_jobs` | 0 | registry **98%**, jobs **95%**, agents **91%**, total 94% |
| `ruff check --select E4,E7,E9 ai_bridge/` | 0 | All checks passed |
| `ruff format --check ai_bridge/ tests/` | 1 | 49/51 arquivos — **pré-existente** (main: 41/43). CI roda `ruff format` sem `--check` e mascara isso |
| `node --check ai_bridge/ui/app.js` | 0 | sintaxe válida |
| `gh pr checks 2` | 0 | lint pass, test pass |
| `scripts/agents_screen_e2e.py` (pywebview) | 1 | **BLOCKED_BY_EXTERNAL**: `pythonnet` não inicializa o runtime .NET nesta máquina |

## Evidência de descoberta real (sanitizada)

`agent_registry.discover(force=True)` nesta máquina:

```
codex     wrapper_rejected  C:\Users\...\npm\codex.CMD
claude    wrapper_rejected  C:\Users\...\npm\claude.CMD
cursor    unavailable       -
copilot   discovered        C:\Users\...\VS Code\bin\copilot-shim\copilot.EXE   (exit 127)
gemini    unavailable       -
opencode  unavailable       -
counts: total 6 · discovered 1 · unavailable 3 · executable 0
```

Nenhum segredo, nenhum token, nenhum prompt. O único processo iniciado é `--version`.

## Validação da tela (DOM real, transporte substituído)

`scripts/agents_screen_e2e.py` não roda por causa do `pythonnet`; a tela foi
exercitada em Chromium via Playwright carregando o `index.html` real com o
**payload real** do backend injetado no lugar do `pywebview.api`:

```
focused=btn-agents  aria_current=page  busy=false  cards=6
badges: wrapper bloqueado, wrapper bloqueado, não encontrado, instalado, não encontrado, não encontrado
claims: "autenticação: desconhecida · conectado: n/a · não testado" (6x)
summary: 1 Encontrados · 3 Indisponíveis · 0 Executáveis
notes: "versão: erro ao executar — exit 127" (copilot)
no_overflow=true
falha forçada -> error_visible=true, message="falha forçada para teste", busy=false
```

Screenshot verificado manualmente (760×1000): cartões legíveis, diagnóstico em
linha própria, nenhum botão de execução.

## Arquivos alterados

Novos: `ai_bridge/agent_registry.py`, `scripts/agents_screen_e2e.py`,
`tests/test_agent_registry.py`, `tests/test_ui_agents.py`,
`tests/test_f1_hardening.py`, `docs/engineering/*`.

Modificados: `ai_bridge/agents.py`, `ai_bridge/agent_jobs.py`,
`ai_bridge/bridge.py`, `ai_bridge/ui/{index.html,app.js,app.css}`,
`.gitignore`, `README.md`, `docs/AGENTS.md`.

## Bugs encontrados e tratados

| # | Achado | Estado |
|---|---|---|
| A1 | Preflight recusava provedor OAuth/`env_key` (botão "AI Bridge" falhava) | **corrigido** + 4 testes |
| S1 | Saída de agente sem limite | **corrigido** (`max_output_bytes`) |
| S2 | Timeout não matava a árvore | **corrigido** (`_terminate_tree` confirma) |
| S3 | Workspace sem allowlist / UNC | **corrigido** |
| S7 | Estados de cancelamento inalcançáveis | **corrigido** |
| S8 | Job preso em `running` após crash | **corrigido** (`interrupt_stale`) |
| S9 | Sem listagem de jobs | **corrigido** (`list`) |
| S10 | SQLite sem WAL/migração | **corrigido** |
| S11 | Wrappers `.cmd/.bat/.ps1` | **mitigado** (recusa explícita) |
| S4 | Flags de CLI não validadas por versão | aberto (F2) |
| S5 | Prompt em `argv` | aberto (F2: stdin/arquivo) |
| S6 | Worktree não é limpo após sucesso | aberto (política: inspeção) |
| CI-1 | CI roda `ruff format` mutando a árvore | aberto (trocar por `--check`) |

## Riscos e bloqueios

- **BLOCKED_BY_EXTERNAL**: E2E desktop real (`entry.py`, `desktop_smoke.py`,
  `agents_screen_e2e.py`) por falha do `pythonnet`/runtime .NET.
- **BLOCKED_BY_EXTERNAL**: execução real de agente — nenhum CLI P0 nativo
  instalado nesta máquina; e por política de UX0 a execução está desligada.
- **Ambiente**: escritas em `%TEMP%` travam este Python. Rodar testes com
  `TEMP/TMP/TMPDIR` apontando para `.tmpdir/` (ignorado no git).

## Próximo comando reproduzível

```powershell
cd ai-bridge-main
$env:TEMP=(Resolve-Path .tmpdir).Path; $env:TMP=$env:TEMP; $env:TMPDIR=$env:TEMP
.\.venv\Scripts\python.exe -m pytest tests -q
```

Próxima fase: **ciclo B/F2** — Adapter SDK com contratos P0 e estratégia segura
para wrappers do Windows, antes de qualquer execução mutável (UX1).
