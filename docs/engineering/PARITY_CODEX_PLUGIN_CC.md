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

Estado real medido em 2026-11-30 (HEAD `82dcdb4`) com `agent_registry.discover`. Quatro
colunas independentes: implementação, instalação, autenticação e homologação ao vivo —
PASS numa não preenche as outras.

| Agente | Implementação | Instalação | Autenticação | Homologação ao vivo |
|---|---|---|---|---|
| **Codex** | adaptador `delegate` e `review` | **sim** — `codex-cli 0.172.0` (node-shim) | sessão OAuth presente (expira 2026-12-09) | **BLOCKED_BY_EXTERNAL** (ACL de `~/.codex`) |
| **Claude Code** | adaptador `delegate` | **sim** — `2.1.332` (nativo) | sessão OAuth presente (expira 2026-12-01 00:28) | **BLOCKED_BY_EXTERNAL** |
| **GitHub Copilot CLI** | adaptador existe | **sim** — `1.0.117` (nativo) | desconhecida (não testada) | **NOT_RUN** |
| **Gemini CLI** | adaptador existe | **sim** — `0.71.1` | desconhecida | **NOT_RUN** |
| **OpenCode** | adaptador existe | **sim** — `1.19.6` | desconhecida | **NOT_RUN** |
| **Cursor** | adaptador existe | **parcial** — `cursor-agent.CMD` presente e recusado: `wrapper_rejected` (shim de shell sem destino executável) | não aplicável | **UNSUPPORTED** para lançar |
| **Aider · Qwen · REA Agents · Mistral Vibe · Kimi** | descoberta only | **sim** — `0.86.2` · `0.29.1` · `6.10.1` · `3.1.5` · `2.8.1` | desconhecida | **NOT_RUN** |
| **Qoder · Windsurf · Amp · Cline · Continue · Grok · Crush · Goose** | descoberta only | **não** (comando ausente) | não aplicável | não aplicável |

Contagem medida: `{total: 19, discovered: 10, unavailable: 9, executable: 6}` — os 6
"executáveis" são os que têm adaptador; a política vigente autoriza **2** (`codex`,
`claude`), e é isso que a tela mostra como "2 Executáveis".

### Confirmado ou corrigido nesta rodada

As linhas **PASS** de comandos e propriedades continuam válidas: `review`, `status`,
`cancel`, background jobs, MCP, delegação e isolamento de workspace seguem com o mesmo
código e testes verdes. O que mudou foi só a matriz por agente acima, que estava presa em
uma medição antiga (Codex 0.171.0, "Cursor/Gemini/OpenCode não instalados", Copilot 127).

Diferenças que permanecem por decisão de produto, não por defeito: sem plugin de slash
commands, sem hooks `SessionStart`/`Stop` e sem persistir a saída do agente.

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
