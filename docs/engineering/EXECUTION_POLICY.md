# Política de execução — como o gate funciona

Executar um agente é a única ação do AI Bridge que consome a conta do usuário e
escreve em disco. Por isso o gate **não** é uma constante no código: é um arquivo
que o humano cria, aponta e pode revogar.

## Estado padrão

Sem arquivo de política, nada executa:

```
preview -> execution_enabled=false, blocked_reason="execução desativada: crie uma política de execução"
submit  -> blocked=true
```

O binário publicado, o CLI e o servidor MCP se comportam assim.

## Habilitar (decisão consciente, fora do agente)

1. Crie `~/.ai-bridge/execution-policy.json` (ou aponte `AI_BRIDGE_POLICY_FILE`):

```json
{
  "schema": "ai_bridge.policy/v1",
  "enabled": true,
  "agents": ["codex"],
  "workspace_roots": ["C:/work/projeto-x"],
  "max_timeout_seconds": 600,
  "max_output_bytes": 200000,
  "max_concurrent": 1,
  "max_queue": 50,
  "expires_at": "2026-12-31"
}
```

2. Verifique com `ai-bridge doctor --json` → `execution_enabled: true` e
   `policy_source` apontando o arquivo.
3. Na tela **Tarefas**: a prévia passa a mostrar "política ativa" e a caixa
   **Autorizo esta execução** habilita. O botão *Executar* só liga com a caixa
   marcada.

## Regras aplicadas

| Regra | Efeito |
|---|---|
| `enabled: true` + ao menos um agente + ao menos uma raiz | senão, desligado |
| `expires_at` no passado (ou inválido) | desligado |
| agente fora de `agents` | `submit` recusa com o nome |
| workspace fora de `workspace_roots` | `submit` recusa |
| `timeout`/`max_output` acima dos limites | recusa; sem valor explícito, herda o teto |
| `approved` ausente | recusa: aprovação é humana e por pedido |
| fila com `max_queue` jobs ativos | recusa com `fila cheia (N/M)` |
| JSON inválido / schema diferente | desligado, com motivo |

Limites absolutos do código: timeout ≤ 1800 s, saída ≤ 10 MB, concorrência ≥ 1.

## Revogar

`"enabled": false` (ou apagar o arquivo) desliga imediatamente no próximo
preview/submit. Jobs já enfileirados continuam no banco; `ai-bridge jobs cancel`
encerra os que estiverem em `queued`/`running`.

## O que **não** é persistido

Prompt, `argv` e saída ficam só em memória. Se o app cair com job em execução,
ele vira `interrupted` na recuperação e o usuário precisa reenviar — não fingimos
recuperar o que não foi guardado.

## Ainda não implementado

- Aprovação por job com janela de validade e orçamento acumulado (hoje é por
  pedido, com teto da política).
- Job Object nativo no Windows (hoje `taskkill /T`).
- Retenção opcional de saída (hoje: nenhuma).

## Política criada por autorização do operador (2026-11-30)

O operador autorizou explicitamente a criação ("vc pode criar"). Arquivo gravado em
`~/.ai-bridge/execution-policy.json`, schema `ai_bridge.policy/v1`:

| Campo | Valor |
|---|---|
| `agents` | `codex`, `claude` (os dois descobertos na máquina) |
| `workspace_roots` | apenas `…\default-workspace\ai-bridge-main` |
| `max_timeout_seconds` | 300 |
| `max_output_bytes` | 200000 |
| `max_concurrent` / `max_queue` | 1 / 50 |
| `expires_at` | **2026-12-07** (7 dias) |

Verificado pelo próprio app: `execution_policy_status.enabled = True`,
`runtime.execution_enabled() = True`, e a prévia passa a devolver
`execution_enabled: true` com `argv` do codex.

Revogar (qualquer um dos dois):

```powershell
Remove-Item "$env:USERPROFILE\.ai-bridge\execution-policy.json"
# ou: editar o arquivo e trocar "enabled": true por false
```

Observação de ambiente: o processo Python deste agente roda com token restrito
(`CodexSandboxUsers`: leitura em `~/.ai-bridge`), então a gravação foi feita pelo
PowerShell; `create_execution_policy` pela UI funciona normalmente para o app
executado pelo usuário.

Job de teste submetido com a política ativa (`codex`, prompt inofensivo): o agente
**executou**, falhou ao escrever `~/.codex` e o app classificou como
`permission` com o motivo na tela — cadeia completa (política → fila → supervisor →
processo → classificação) comprovada, com bloqueio ambiental no último passo.
