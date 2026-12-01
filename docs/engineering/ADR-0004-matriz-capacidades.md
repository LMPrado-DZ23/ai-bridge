# ADR-0004 — Matriz de capacidades por agente e versão (R4)

- **Data:** 2026-12-01
- **Estado:** aceita (fatia 1)
- **Fase:** R4 de `PRODUCT_COMPLETION.md`
- **Contexto:** a documentação do produto afirmava "6 adaptadores de execução" quando o
  contrato governado (`adapters/execution.ADAPTERS`) tem **2**. Duas camadas diferentes
  estavam sendo somadas: comando de lançamento e modo de execução. Além disso, não havia
  registro verificável de quais flags cada CLI instalada realmente oferece.

## Decisão

1. **Separar as camadas, sempre.** `launch` (comando em `agents.COMMANDS`) e `adapters`
   (modos em `adapters/execution.ADAPTERS`) aparecem em colunas distintas. Ter lançamento
   sem adaptador é **trabalho pendente**, não incompatibilidade.
2. **Capacidade só com evidência.** `capabilities_from_help` marca `true` apenas quando a
   flag aparece no `--help` da versão instalada. Sem binário, sem help legível ou sem a
   flag: `unknown` (chave ausente), nunca `true` por suposição.
3. **Cache por versão**, 7 dias (`agent-capabilities.json`): a matriz não dispara
   `--help` a cada consulta e um upgrade de versão invalida a entrada automaticamente.
4. **`-y/--yes` só conta como não-interativo** quando o próprio help menciona confirmação.
   Evita ler "y" de qualquer lugar e concluir algo que o binário não declara.
5. **Medição paralela** (6 workers), como na descoberta: 11 binários em segundos, não
   minutos.
6. **A matriz não habilita execução.** Ela descreve; quem executa é `runtime` + política.

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| Tabela escrita à mão por agente | Envelhece na primeira atualização de CLI e vira invenção |
| `pip/npm` metadata como fonte de capacidades | Descreve pacote, não flags reais do binário instalado |
| Assumir flags "padrão de mercado" (`-p`) | Foi exatamente o erro que gerou a afirmação errada sobre adaptadores |
| Sem cache | 10 s por agente, a cada abertura de tela |

## Consequências

- `ai-bridge agents matrix` passa a ser a fonte para a documentação de compatibilidade.
- A correção (6 lançamentos × 2 adaptadores) está registrada em
  `PARITY_CODEX_PLUGIN_CC.md` e em `V4-CONFORMANCE.md`.
- Quatro agentes têm forma não-interativa **documentada no próprio help** e ainda não têm
  adaptador: `copilot` (`-p/--prompt`), `opencode` (`run`), `qwen` (`-p/--prompt`),
  `kimi` (`-p/--prompt`). Isso está `NOT_RUN`, não "feito".

## Verificação

`tests/test_agent_capabilities.py` (8): parser não inventa flag, capacidades só do help,
`-y` exigindo evidência, probe sem binário, separação launch/adapters, `unavailable` em vez
de adivinhação, cache por versão, linhas de resumo.


## Dois defeitos de medição que escondiam agentes (2026-12-01)

Ao completar os adaptadores de `aider` e `vibe`, dois erros de medição apareceram — ambos
faziam a matriz dizer "não observado" para uma CLI **instalada**:

1. **Timeout curto**: `PROBE_TIMEOUT_SECONDS = 10` não cobre o cold start do aider (>10 s).
   Agora há um retry único com `PROBE_TIMEOUT_SLOW_SECONDS = 45` quando a primeira tentativa
   falha por timeout, e o resultado registra `slow_retry: true`.
2. **Truncamento alfabético**: `parse_flags(...)[:60]` cortava `--message` e `--yes-always`
   (aider declara centenas de flags; `m` e `y` ficam no fim da ordenação). Agora
   `_flags_for_display()` mostra primeiro as flags mapeadas em `FLAG_CAPABILITIES`.

Com a medição corrigida, os dois passaram a ter adaptador **com evidência**:

| Agente | argv montado | Exigência |
|---|---|---|
| aider | `aider --message <prompt> --yes-always` | as duas flags verificadas; sem `--yes-always` o plano é bloqueado (ele perguntaria antes de editar e o job travaria) |
| vibe | `vibe -p <prompt>` | `--prompt`/`-p` verificado |

`qoder`, `rea-agents`, `windsurf`, `amp`, `cline` e `continue` continuam **sem adaptador**:
não declaram flag não interativa no help instalado, e inventar uma seria pior do que não
executar.


## A segunda via de execução foi desligada (2026-12-01)

`agents.delegate()` roda `Popen` direto, com o prompt em `argv` e **sem** consultar
`execution_policy` — o oposto da regra "`runtime.submit` é a única porta". Ela sobreviveu por
causa da suíte histórica (`test_f1_hardening`, `test_agents`).

Em vez de apagar (e perder a cobertura de higiene de socket/prazo daquela suíte), a função
passou a **recusar por padrão**:

* sem `AI_BRIDGE_ALLOW_LEGACY_DELEGATE=1` ela levanta `RuntimeError` apontando para
  `runtime.submit`;
* a suíte histórica liga a flag numa fixture autouse, deixando claro que é legado;
* um teste varre `ai_bridge/` e falha se a via legada for referenciada fora de `agents.py`.

Assim, uma religação acidental (um botão antigo voltando a chamar `delegate`) falha alto em
vez de executar fora da política.
