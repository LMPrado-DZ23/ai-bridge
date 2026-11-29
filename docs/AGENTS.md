# Agent orchestration preview

> Estado após F1 (ciclo A): o runner foi endurecido, mas **execução continua
> desligada na interface**. A tela Agentes apenas descobre CLIs.

This optional Python module preserves the existing proxy and desktop app.

```python
from ai_bridge.agents import discover, delegate
print(discover())
# Only after reviewing the destination and repository:
# delegate("codex", "Review the project", "/path/to/repo", consent=True)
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

## Limitações que continuam válidas

Git worktree isola edições, **não** é sandbox: o agente vê outros arquivos e a
rede conforme as próprias permissões. Não use com repositórios sensíveis.
Flags de CLI (ex.: `--sandbox workspace-write`) ainda não são validadas por
versão instalada; o prompt ainda vai em `argv`. MCP, supervisor com lease,
consenso, plugins nativos, instalação e testes reais contra provedores
continuam pendentes (ciclos B/C).
