# COMPATIBILITY_MATRIX — paridade com codex-plugin-cc e adaptadores de agente

Taxonomia única: **SUPPORTED** · **UNSUPPORTED** · **UNKNOWN**.
Nenhuma célula é SUPPORTED sem teste executado.

> Escopo desta sessão: ciclo **A/UX0**. Execução de agente está desligada por
> política; a matriz registra o que existe hoje e o que depende de F2–F5.

## 1. Paridade funcional — codex-plugin-cc → AI Bridge

Referência de comportamento: plugin oficial da OpenAI para Claude Code
(`review`, `adversarial-review`, `rescue`, `transfer`, `status`, `result`,
`cancel`, `setup`, `background`, `review gate`, slash commands).
Não copiamos código nem alegamos afiliação; comparamos **capacidades**.

| Capacidade oficial | Adaptador AI Bridge | Ação na UI | CLI/MCP | Teste | Resultado | Lacuna |
|---|---|---|---|---|---|---|
| REVIEW (diff real, somente leitura) | nenhum | — | — | — | **UNKNOWN** | Depende de F5 (UX2) |
| ADVERSARIAL REVIEW | nenhum | — | — | — | **UNKNOWN** | Depende de F5 (C) |
| RESCUE / DELEGATE | `agents.delegate` (experimental, sem UI) | — | — | `tests/test_f1_hardening.py` | **UNSUPPORTED** como produto | Execução desligada; falta supervisor e aprovação |
| TRANSFER (contexto portátil) | nenhum | — | — | — | **UNKNOWN** | Depende de F5 |
| STATUS (jobs persistentes) | `agent_jobs.JobStore.list()` | — | — | `test_f1_hardening.py::test_list_*` | **UNSUPPORTED** na UI | Store pronto; falta tela e job runner |
| RESULT | nenhum | — | — | — | **UNKNOWN** | Depende de F3 |
| CANCEL (árvore de processos) | `agents._terminate_tree` + `JobStore.cancel/confirm_cancelled` | — | — | `test_terminate_tree_kills_a_real_process_and_confirms`, `test_posix_*`, `test_delegate_timeout_*` | **SUPPORTED** no núcleo (Windows: `taskkill /T`; POSIX: process group) | Sem botão/CLI ainda; Job Object nativo não implementado |
| SETUP / DOCTOR | `agent_registry.discover` | **Tela Agentes** (descoberta, versão, caminho, motivo) | — | `tests/test_agent_registry.py` (21), `tests/test_ui_agents.py` (15) | **SUPPORTED** (descoberta) | Sem `doctor` de autenticação |
| BACKGROUND (job sobrevive à janela) | nenhum supervisor | — | — | — | **UNKNOWN** | Depende de F3 |
| REVIEW GATE opt-in | nenhum | — | — | — | **UNKNOWN** | Depende de F5 |
| PLUGINS / SLASH COMMANDS | nenhum | — | — | — | **UNSUPPORTED** nesta versão | Sem plugin SDK instalado |

## 2. Matriz por adaptador de agente (P0)

Estado medido nesta máquina (Windows 11, Python 3.12.10) com
`agent_registry.discover(force=True)`. **Descobrir não é autenticar nem executar.**

| Agente | Descoberta | Versão | Autenticação | Execução | Evidência |
|---|---|---|---|---|---|
| Codex CLI | `wrapper_rejected` (`codex.CMD`, shim npm) | não lida | UNKNOWN | desligada | `docs/engineering/PROGRESS.md` |
| Claude Code | `wrapper_rejected` (`claude.CMD`, shim npm) | não lida | UNKNOWN | desligada | idem |
| Cursor CLI | `unavailable` (não está no PATH) | — | UNKNOWN | desligada | idem |
| GitHub Copilot CLI | `discovered` (`copilot-shim\copilot.EXE`) | erro (`exit 127`) | UNKNOWN | desligada | idem |
| Gemini CLI | `unavailable` | — | UNKNOWN | desligada | idem |
| OpenCode | `unavailable` | — | UNKNOWN | desligada | idem |

Consequência honesta: **nenhum agente P0 é executável hoje**, e dois dos mais
importantes aparecem apenas como wrapper de shell. Instalar a CLI nativa (`.exe`)
é o requisito para que a descoberta os trate como `discovered`.

### Por que wrapper é recusado

No Windows, `npm` instala `codex.cmd`/`claude.cmd`. Executá-los exigiria
`cmd.exe`, reabrindo superfície de injeção de comando. A estratégia segura
(exigir binário nativo) está implementada e testada
(`test_windows_wrapper_is_rejected_instead_of_executed`). Estratégia
alternativa — resolver o `.cmd` até o `.js` e chamar `node` — fica para F2,
com testes próprios por versão.

## 3. Matriz de recursos do desktop (estado real)

| Recurso | Backend | UI | Estado |
|---|---|---|---|
| Gateway de provedores (API key/OAuth/cookie/env) | `proxy.py`, `oauth.py` | Provedores | SUPPORTED (pré-existente) |
| Conexão de destinos (Claude Code/Desktop, Codex) | `claude_code.py`, `claude_desktop_gateway.py`, `codex.py` | Destinos | SUPPORTED (pré-existente) — ver achado A1 corrigido |
| Descoberta de agentes | `agent_registry.py` | **Agentes** | SUPPORTED (novo em UX0) |
| Execução de agente | `agents.py` (experimental) | — | UNSUPPORTED por política |
| Jobs / tarefas | `agent_jobs.py` (store pronto) | — | UNSUPPORTED na UI |
| MCP server/client | — | — | UNKNOWN (F4) |
| Workflows / consenso | — | — | UNKNOWN (F5) |


