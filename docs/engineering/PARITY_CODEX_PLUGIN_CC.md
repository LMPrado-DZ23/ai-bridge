# Paridade funcional — `codex-plugin-cc` vs AI Bridge

Referência: `https://github.com/openai/codex-plugin-cc` (README lido em 2026-11-30).
Cada linha traz **evidência executável** no repositório, não declaração.

Legenda: **PASS** implementado e testado · **PARCIAL** mecanismo equivalente com
escopo diferente · **AUSENTE** não implementado · **UNSUPPORTED** fora do escopo
declarado.

## Comandos do plugin

| Comando do plugin | AI Bridge | Evidência | Observação |
|---|---|---|---|
| `/codex:review` | **PASS** | `ai-bridge review check` (CLI), tela **Revisões**, adapter `codex: review` | findings estruturados com dedup e verificação de linha |
| `/codex:adversarial-review` | **PARCIAL** | `ai-bridge consensus check` (`consensus.py`), `workflow` | existe consenso adversarial com divergência registrada; **não** há o parâmetro de foco livre do plugin — o foco vai no objetivo do job |
| `/codex:rescue` | **PARCIAL** | `runtime.submit(mode='delegate')`, supervisor, tela **Tarefas** | delegação existe; **não** há `--resume` de thread anterior |
| `/codex:transfer` | **PARCIAL** | `ai-bridge handoff export` (`context_exchange.py`) | transfere **contexto portátil** (objetivo, decisões, diff, pendências) em vez de importar sessão do Claude Code |
| `/codex:status` | **PASS** | `ai-bridge jobs list/status`, tela **Tarefas** | |
| `/codex:result` | **PARCIAL** | `ai-bridge jobs result` | mostra estado e motivo de falha; **a saída do agente não é persistida** por política (privacidade) |
| `/codex:cancel` | **PASS** | `ai-bridge jobs cancel`; `Supervisor.cancel` + `confirm_cancelled` | cancelamento só é confirmado com término comprovado |
| `/codex:setup` | **PARCIAL** | `ai-bridge doctor`, `agents list`, tela **Agentes** | diagnostica instalação/autenticação; **não** instala Codex |
| Review gate (hook `Stop`) | **PARCIAL** | `workflow.stop_reason` + `consensus` | existe stop-gate com limite de iterações, mas **não** integrado a hooks de um host externo |

## Propriedades da plataforma

| Propriedade | AI Bridge | Evidência |
|---|---|---|
| Background jobs | **PASS** | `supervisor.py`: fila SQLite, `claim_next` atômico, lease + heartbeat, `reclaim_expired`; `test_supervisor.py` (28) |
| Session lifecycle | **PARCIAL** | estados explícitos `queued/running/succeeded/failed/timed_out/cancelled/interrupted`; `run_once` marca `interrupted` após reinício. **Não** retoma sessão de agente |
| Hooks | **AUSENTE** | não há integração com `SessionStart`/`Stop` de Claude Code |
| Integração por comandos | **PARCIAL** | CLI completa (`doctor`, `agents`, `jobs`, `mcp`, `handoff`, `review`, `consensus`, `workflow`, `workspaces`) + binário `ai-bridge-cli.exe`; **não** há plugin de slash commands |
| Integração MCP | **PASS** | `mcp_server.py`, 8 ferramentas `bridge_*`, stdio; interop test com SDK real |
| Delegação entre agentes | **PASS** | `handoff` + jobs com `agent` por tarefa + `workflow` DAG |
| Isolamento de workspaces | **PASS** | `workspaces.py` (cadastro validado) + `execution_policy.workspace_roots` + `prepare_request` (recusa UNC e fora das raízes) |

## Matriz por agente

Estado real medido nesta máquina (`agent_registry.discover(force=True)`):

| Agente | Descoberto | Execução | Evidência |
|---|---|---|---|
| **Codex** | **sim** (`codex-cli 0.171.0`, via `node-shim`) | **sim** — `delegate` e `review` | `adapters/execution.py: ADAPTERS['codex'] = {delegate, review}` |
| **Claude Code** | **sim** (`2.1.332`) | **sim** — `delegate` (`-p`) | `ADAPTERS['claude'] = {delegate}` |
| **Cursor** | **não** (não instalado) | **UNSUPPORTED** (sem adaptador) | descoberta declara `unavailable` |
| **GitHub Copilot** | **não** — o comando existe mas sai **127** ("CLI was not found") | **UNSUPPORTED** | após C28: `installed=False`, `state=unavailable`, `detail=exit 127` |
| **Gemini CLI** | **não** (não instalado) | **UNSUPPORTED** | |
| **OpenCode** | **não** (não instalado) | **UNSUPPORTED** | |

Contagem após o C28: `{total: 6, discovered: 2, unavailable: 4, executable: 0}`.

**Não confundir** — declarado explicitamente:

| Nível | AI Bridge |
|---|---|
| Implementação | 6 agentes com spec de descoberta; 2 com adaptador de execução |
| Instalação | verificada por probe (`--version`), não presumida |
| Autenticação | detectada apenas por existência de credencial local; **não** validada por chamada real |
| Homologação ao vivo | **não executada** neste host (ACL bloqueia execução de agente) |

## Diferenças estruturais (não são lacunas)

1. O plugin é um **plugin de host** (vive dentro do Claude Code, usa hooks e slash
   commands). O AI Bridge é um **aplicativo com proxy local**: os mesmos fluxos
   existem via app, CLI e MCP, mas não dentro do Claude Code.
2. O plugin delega ao **app server do Codex**; o AI Bridge delega a **CLIs de
   vários fornecedores** através de adaptadores, com gate de política e aprovação.
3. O plugin **retém a saída** do job para `/codex:result`; o AI Bridge **não
   persiste saída** por decisão de privacidade — mostra estado e motivo.
