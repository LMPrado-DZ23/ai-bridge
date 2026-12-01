# Agent orchestration preview

> Estado após A, B, C e F8: descoberta, adapter SDK, contrato de execução,
> supervisor durável, MCP, handoff portátil, revisão estruturada, consenso, DAG de
> workflow, workspaces autorizados e telas correspondentes. **Execução continua
> desligada por padrão** — ligar exige política criada pelo humano e aprovação por
> pedido (`docs/engineering/EXECUTION_POLICY.md`).

This optional Python module preserves the existing proxy and desktop app.

```python
from ai_bridge import agent_registry
print(agent_registry.discover()['counts'])          # descoberta, sem executar

from ai_bridge import runtime
# Só depois de criar a política e com aprovação explícita:
# runtime.submit("codex", "review", "/caminho/repo", "revise o diff",
#                approved=True, store=..., supervisor=...)
```

## Garantias do runner (F1)

- Saída do agente truncada em `max_output_bytes` (padrão 200 000 caracteres).
- Timeout encerra a **árvore de processos** e devolve `terminated` =
  `confirmed` | `unknown`; o texto só é reportado como cancelado quando o
  processo realmente saiu.
- Workspace precisa resolver dentro de `allowed_roots` quando informado;
  caminhos UNC e wrapper de shell (`.cmd/.bat/.ps1`) são recusados.
- Sem `shell=True` em nenhum caminho; prompt que começa com `-` é rejeitado.

## Persistência de jobs (F1)

`ai_bridge/agent_jobs.py` mantém apenas metadados (nunca prompt ou saída):
estados `queued/running/cancel_requested/cancelled/succeeded/failed/timed_out/interrupted`,
`cancel()` + `confirm_cancelled()`, `interrupt_stale()` para recuperação após
crash, `list()` para consulta, WAL e schema versionado.

## Supervisor (F3) e política (UX1)

`ai_bridge/supervisor.py` executa via runner injetado, com fila FIFO, claim
atômico (`BEGIN IMMEDIATE`), lease + **heartbeat durante o job**, detecção de
worker morto por vencimento, cancelamento que só é confirmado quando o processo
sai, idempotência por chave e backpressure (`max_queue`).
`ai_bridge/runtime.py` é a **única porta de execução**: política habilitada +
`approved=True` + pedido dentro dos limites. Prompt vai por **stdin** quando o
modo exige; a saída não é persistida por padrão (só `failure_kind`/`failure_hint`).
Persistir resultado é recurso separado e **opt-in** do R2
(`ai_bridge/task_results.py`, ADR-0002): exige consentimento por job e o bloco
`settings.results` ligado; sem isso continua efêmero.

## MCP (F4)

`ai-bridge mcp serve` fala MCP por stdio com o SDK oficial; ferramentas
`bridge_*` são somente leitura por padrão e `bridge_submit_job` recusa sem
política. Instalação: `pip install "dz23aibridge[mcp]"`.

## Limitações que continuam válidas

Git worktree isola edições, **não** é sandbox: o agente vê outros arquivos e a
rede conforme as próprias permissões. Não use com repositórios sensíveis.
`taskkill /T` é usado no Windows (sem Job Object nativo). Revogar a política
impede novos pedidos, mas não aborta um job em andamento — para isso existe
`ai-bridge jobs cancel`.

Consenso, workflows, revisão e workspaces **existem** (ciclo C): ver
`ai_bridge/consensus.py`, `workflow.py`, `review.py`, `context_exchange.py` e as
telas Revisões/Workflows/MCP. O que segue pendente é **plugin nativo de host**
(slash commands dentro do Claude Code), marketplace e integração com hooks do host
— ver `docs/engineering/PARITY_CODEX_PLUGIN_CC.md`.
