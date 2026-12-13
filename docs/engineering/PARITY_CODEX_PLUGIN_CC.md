# Paridade funcional — `codex-plugin-cc` vs AI Bridge

Referência: `https://github.com/openai/codex-plugin-cc` (README lido em 2026-11-30).
Cada linha traz **evidência executável** no repositório, não declaração.

Legenda: **PASS** implementado e testado · **PARCIAL** mecanismo equivalente com
escopo diferente · **AUSENTE** não implementado · **UNSUPPORTED** fora do escopo
declarado.

> **Atualização corrente (HEAD da branch verificável por `git rev-parse HEAD`, 2026-12-05):** o launcher Windows do
> Cursor agora é resolvido sem shell: `cursor-agent.cmd` → `node.exe` + `index.js`
> versionados. Isso melhora descoberta/lançamento seguro, mas não prova autenticação
> nem execução live; a política de execução continua desligada.
>
> No Windows local, o Qoder CLI instalado em `~/.qoder/bin/qodercli/` também é
> descoberto fora do `PATH` (`qoder=discovered`, `1.1.106`, via `native`). O
> estado de autenticação permanece desconhecido sem uma verificação oficial.
>
> `current-head: branch-tip; current-ci: workflow`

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
| Integração MCP | **PASS** | `mcp_server.py`, 11 ferramentas `bridge_*` (inclui as 3 de resultado), stdio; interop real via `ClientSession`, com `tools/call` das ferramentas de resultado |
| Delegação entre agentes | **PASS** | `handoff` + jobs com `agent` por tarefa + `workflow` DAG |
| Isolamento de workspaces | **PASS** | `workspaces.py` (cadastro validado) + `execution_policy.workspace_roots` + `prepare_request` (recusa UNC e fora das raízes) |

## Fora de escopo nesta sessão — NOT_IN_SCOPE

Estas linhas **não** são `UNSUPPORTED`: são decisões de produto adiadas. Ficam no
roadmap `docs/engineering/PRODUCT_COMPLETION.md`.

| Item | Estado | Roadmap |
|---|---|---|
| Plugin nativo opcional, separado do app | **NOT_IN_SCOPE** | R3 |
| Slash commands, quando o host suportar | **NOT_IN_SCOPE** | R3 |
| Hooks `SessionStart`/`Stop` (ou equivalente oficial) | **NOT_IN_SCOPE** | R3 |
| Retomada de sessão | **NOT_IN_SCOPE** | R2 |
| Transferência de contexto além do handoff existente | **NOT_IN_SCOPE** | R2 |
| Consulta ao conteúdo do resultado da tarefa | **NOT_IN_SCOPE** | R2 |
| Adaptador de execução para agente que ainda não tem | **NOT_IN_SCOPE** | R4 |
| Instalação facilitada (comando oficial + login na ficha) | **PASS** | `AgentSpec.install/login`: 23 de 26 CLIs com comando por sistema e URL; sem doc oficial a ficha diz `sem comando oficial`; script remoto só copia |

A saída do agente continua sem persistência; nada de armazenamento novo nesta sessão.

## Matriz por agente

Artefatos deste ciclo construídos no commit `e13f847`; o commit que contém este parágrafo é posterior e só altera documentação.

Medido em 2026-11-30 (HEAD `024970b` (build) / `859472a` (docs)) com `agent_registry.discover` no host desta sessão. Cinco colunas
**independentes**: nenhuma preenche a outra.

Legenda: adaptador = implementado no runner · binário = presente no PATH ou em
`~/.<app>/bin` · execução = disponível pelo processo do app · homologação = tarefa real
executada pelo app.

| Agente | Adaptador | Binário | Autenticação | Execução | Homologação |
|---|---|---|---|---|---|
| **Codex** | implementado (`delegate`, `review`) | instalado `0.172.0` | sessão OAuth presente (expira 2026-12-09) | **bloqueada** — ACL de `~/.codex` | **não executada** |
| **Claude Code** | implementado (`delegate`) | instalado `2.1.332` | sessão OAuth presente (expira 2026-12-01 00:28) | **bloqueada** — sem escrita no home | **não executada** |
| **GitHub Copilot CLI** | implementado | instalado `1.0.117` | desconhecida (não testada) | disponível na política? não autorizado | **não executada** |
| **Gemini CLI** | implementado | **instalado `0.71.1`** | desconhecida | não autorizado pela política | **não executada** |
| **OpenCode** | implementado | **instalado `1.19.6`** | desconhecida | não autorizado pela política | **não executada** |
| **Cursor** | implementado | **parcial** — `cursor-agent.CMD` resolvido para launcher versionado via `node-shim` | desconhecida | bloqueada pela política | **não executada** |
| **Qwen · Kimi** | implementado | instalados `0.29.1` · `2.8.1` | desconhecida | plano montado (`-p`), execução não realizada | **não executada** |
| **Aider** | implementado (2026-12-01) | `0.86.2` | desconhecida | `--message` + `--yes-always` verificados | **não executada** |
| **Mistral Vibe** | implementado (2026-12-01) | `3.1.5` | desconhecida | `-p/--prompt` verificado | **não executada** |
| **REA Agents · Qoder** | não implementado | instalado `6.10.1` | desconhecida | sem flag não interativa verificada | **não executada** |
| **Qoder · Windsurf · Amp · Cline · Continue · Grok · Crush · Goose** | não implementado | **não instalado** | não aplicável | sem adaptador | **não executada** |

Contagem medida: `{total: 19, installed: 11, with_launch: 6, with_adapters: 2}`.

**Correção de uma afirmação anterior deste documento:** havia aqui "6 adaptadores de
execução". São duas camadas diferentes:

- **lançamento** (`agents.COMMANDS`, 6): `codex`, `claude`, `cursor`, `copilot`,
  `gemini`, `opencode` — como o runner chama o binário;
- **adaptador governado** (`adapters/execution.ADAPTERS`): `codex` (`review`,
  `delegate`), `claude` (`delegate`) e, desde a fatia 2 do R4, `copilot`, `opencode`,
  `qwen` e `kimi` (`delegate`, com prompt em argv) — todos com a flag provada no `--help`
  da versão instalada; a matriz marca `unknown` quando essa flag desaparece.

Ter lançamento e não ter adaptador não é incompatibilidade: é trabalho pendente (R4).

**Divergência com a premissa da sessão:** Cursor, Gemini CLI e OpenCode **não** estão sem
binário — Gemini e OpenCode têm versão lida; Cursor tem launcher versionado resolvido sem
executar o wrapper de shell.
Copilot não sai 127: responde `1.0.117`. Nenhum deles é chamado de autenticado ou
homologado; o que permanece não homologado é autenticação/execução live.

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
