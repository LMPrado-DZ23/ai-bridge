# Product Completion — R1 a R7

Roadmap escrito em 2026-11-30; **estado abaixo verificado no HEAD da branch por `git rev-parse HEAD`**. O texto original
dizia "nada implementado nesta sessão", o que deixou de ser verdade quando R1–R6 começaram a
ser entregues: leia o estado de cada fase, não este parágrafo de abertura. Cada fase traz
estado, aceite, teste e dependência.

<!-- current-head: branch-tip; current-ci: workflow -->

## Encerramento operacional do PR #3 — 2026-12-13 — HEAD da branch (`current-head: branch-tip`)

Esta é a decisão corrente deste documento; os snapshots abaixo permanecem somente para
rastreabilidade histórica. O PR [#3](https://github.com/LMPrado-DZ23/ai-bridge/pull/3)
continua aberto na branch `codex/bridge-goal-continuity-v4`.

| Requisito | Estado | Evidência |
|---|---|---|
| Engenharia e arquitetura | **PASS** | `architecture_check.py` → 52 módulos, 116 arestas, sem ciclos ou lixo rastreado |
| Suíte local | **PASS** | `release_check.py --with-tests` → 1414 passed, 2 skipped, 0 failed |
| CI no HEAD | **PASS quando associado ao HEAD** | conferir runs push/PR filtrando `headSha` pelo resultado de `git rev-parse HEAD` |
| Candidato Windows | **PASS** | portable, wheel, sdist, SBOM, checksums, NSIS e smoke de instalação/desinstalação |
| Homologação live | **BLOCKED_BY_EXTERNAL_DEPENDENCY** | sem sessão/credencial utilizável para fluxo autorizado de cliente/provedor |
| Windows limpo, Defender e SmartScreen | **NOT_RUN/BLOCKED_BY_EXTERNAL_DEPENDENCY** | dependem de VM/máquina externa e observação real |
| Release pública/merge | **NOT_RUN** | não autorizado neste encerramento |

### Decisão de aceite

**ENGINEERING_COMPLETE — desenvolvimento encerrado; homologação externa pendente.**

Este aceite encerra a engenharia do PR #3. Não é `WINDOWS_BETA_READY` nem
`RELEASE_READY`, porque nenhum fluxo live autorizado foi comprovado e não há evidência
de máquina limpa, Defender, SmartScreen ou assinatura. Não iniciar nova funcionalidade
ou refatoração sem defeito reproduzível.

Regra que vale para o documento inteiro: enquanto R1–R6 não estiverem aceitos (ou com
bloqueio externo escrito), o produto **não** pode ser declarado concluído.

---

## R1 — Autenticação do proxy local, compatível com os clientes atuais

- **Estado:** **implementado (parcial)** — gate HTTP, cofre de tokens, CLI, tela e os três
  destinos (Claude Code, Desktop, Codex) enviando token (ADR-0001). Falta homologar cada
  cliente com request real: `NOT_RUN`.
- **Aceite:** todo request ao proxy exige credencial que o próprio cliente envia sem
  bypass; Claude Code, Claude Desktop e Codex Desktop funcionam com a configuração
  documentada; loopback sozinho **não** conta como autorização; recusa é 401 com motivo.
- **Teste:** feito no nível HTTP (18 testes: 401 sem credencial/inválida/revogada/
  expirada, 403 escopo, 429 rate limit, replay, isolamento entre clientes). Falta o
  teste de contrato por cliente com o token real.
- **Dependência:** nada bloqueado; a homologação por cliente exige o app rodando com
  token e um request real de cada cliente (usa credencial existente do proprietário).

## R2 — Resultado de tarefa opcional e retomada de sessão

- **Estado:** **implementado (parcial)** — núcleo, CLI, tela e MCP (ADR-0002): consentimento duplo,
  redação, AES-GCM em repouso, retenção, cota, exclusão individual/lote, exportação e
  CLI, tela (Tarefas → Resultados guardados) e ferramentas MCP
  `bridge_results_list`/`bridge_result_get`/`bridge_result_delete` com escopo
  `results:read`. A diferenciação dos quatro tipos de sessão existe e é verificável
  (`ai-bridge sessions kinds`); retomada **nativa** continua NOT_RUN porque depende de
  suporte oficial declarado pelo agente e execução comprovada.
- **Aceite:** persistir saída é opt-in por job, com consentimento explícito, retenção
  definida, redação, controle de acesso, exclusão sob pedido, cota e criptografia quando
  o conteúdo exigir; modo sem persistência continua o padrão; retomada de sessão de agente
  tem estado explícito e não finge recuperação.
- **Teste:** teste de retenção/exclusão/cota, teste de redação em saída real de agente e
  teste de retomada com processo morto no meio.
- **Dependência:** R1 aceito (não faz sentido guardar conteúdo antes de autenticar quem
  lê) e definição de prazo de retenção pelo proprietário.

## R3 — Plugin separado para Claude Code, com paridade ao `codex-plugin-cc`

- **Estado:** **implementado (parcial)** — (ADR-0003): gerador do plugin no formato oficial,
  11 comandos como wrappers da CLI, `.mcp.json` com o servidor embutido, hooks opt-in e
  review gate com iteração/timeout/orçamento/interrupção; instalar e remover validados em
  pasta descartável. Homologação dentro do host segue **NOT_RUN**.
- **Aceite:** plugin roda como processo separado, fala com o núcleo por interface
  pública, cobre os comandos do `codex-plugin-cc` mapeados em
  `PARITY_CODEX_PLUGIN_CC.md` e não exige o app desktop aberto.
- **Teste:** suíte do plugin contra o núcleo real + mesma matriz de paridade executada,
  com cada linha PASS provada por execução.
- **Dependência:** R1 aceito (o plugin precisa autenticar) e empacotamento do núcleo como
  biblioteca estável.

## R4 — Adaptadores oficiais

- **Estado:** **implementado (parcial)** — matriz de capacidades medida por agente e versão
  (`ai_bridge/agent_capabilities.py`, `ai-bridge agents matrix`), com cache por versão e
  `unknown` quando o `--help` não prova a flag. Adaptadores novos para `copilot`,
  `opencode`, `qwen` e `kimi` implementados com teste de plano e recusa; execução real
  por agente segue **BLOCKED_BY_EXTERNAL** (ACL do host).
- **Aceite:** Codex, Cursor, GitHub Copilot, Gemini CLI, DeepSeek, OpenCode e demais
  agentes descobertos têm adaptador com `--help` medido, modo suportado e falha
  classificada; agente sem adaptador aparece como tal, nunca como disponível.
- **Teste:** por agente, teste de capabilities contra o binário instalado e teste de
  execução com saída controlada; matriz por agente atualizada por execução.
- **Dependência:** binários instalados no host de homologação (não instalar no do
  proprietário sem autorização) e R1 para execução autenticada.

## R5 — Homologação ponta a ponta

- **Estado:** **harness pronto, homologação não executada** — `ai-bridge homologate run`
  mede tudo o que não custa e registra bloqueio nominal; `homologados=0` (nenhum agente
  rodou tarefa real). Ver `docs/engineering/homologation/2026-12-01.json`.
- **Aceite:** cada agente com adaptador executa uma tarefa real pelo app e o resultado é
  registrado com versão, host, saída e classificação de falha; quem não rodou aparece
  como não homologado.
- **Teste:** roteiro por agente executado no host de homologação, com evidência anexada
  (versão, hash do binário, saída truncada).
- **Dependência:** host com home gravável e cota de inferência autorizada pelo
  proprietário; R4 concluído.

## R6 — Instalador, atualização, rollback e desktop por sistema

- **Estado:** **implementado (parcial)** — causa raiz do pywebview diagnosticada e exposta
  no `doctor`; instalador NSIS e portátil construídos, instalados e reinstalados no
  Windows atual com configuração preservada; o ciclo `0.9.0 → 1.0.0 → 0.9.0` também
  foi executado em destino descartável, com registro de versão e limpeza verificados;
  CLI `doctor`, janela nativa e MCP local responderam. Pendem: máquina limpa externa,
  assinatura/SmartScreen, Windows Defender observado e desktop Linux/macOS
  (`NOT_RUN`).
- **Aceite:** instalador Windows construído e testado (instalar, atualizar preservando
  `~/.ai-bridge`, desinstalar, rollback), e app desktop aberto de verdade em Windows,
  Linux e macOS — cada um só depois da execução correspondente.
- **Teste:** instalação/atualização/desinstalação em máquina descartável; abertura do app
  nativo em cada SO com screenshot e versão registrados.
- **Dependência:** hosts macOS/Linux para execução real, máquina Windows limpa ou VM
  descartável para o ciclo completo e R1 aceito (instalador não deve distribuir proxy
  sem autenticação).

## Instalação facilitada (R4/R6)

A tela de Agentes passou a mostrar, por CLI, o comando oficial de instalar (por sistema, com
a URL de onde saiu) e o de login, mais um botão que redispara a descoberta. Script remoto é
copiado, nunca executado; instalar roda com argv fixo, sem shell, sem elevação e só após
confirmação em dois passos. Ver `docs/engineering/COMPATIBILITY_MATRIX.md`.

## R7 — Release estável

- **Estado:** **checklist pronto, publicação pendente** — `scripts/release_check.py` mede
  branch, árvore, tags, hashes, SBOM, docs, CI e ausência de publicação; imprime
  `pronto para publicar: não` enquanto houver NOT_RUN/BLOCKED_BY_EXTERNAL. No CI, o modo
  `--ci` roda como passo bloqueante e cobre tag no HEAD + documentos citando o build; no modo completo ele também extrai o zip portátil, executa o CLI de dentro dele e, com `--with-tests`, roda a suíte e registra a contagem real (0 failed ou reprova). A
  autorização de publicação é do proprietário e não foi pedida.
- **Aceite:** autorização explícita do proprietário e R1–R6 aceitos, ou bloqueio externo
  escrito para cada um que não estiver; tag e publicação só então.
- **Teste:** checklist de release conferido item a item, com o estado de cada R no dia da
  publicação.
- **Dependência:** R1–R6 e decisão do proprietário.

---

## O que **não** está neste roadmap

Não são fases pendentes, são decisões de produto já tomadas e registradas em
`PARITY_CODEX_PLUGIN_CC.md`: sem slash commands no app, sem hooks `SessionStart`/`Stop`
dentro do app desktop, sem persistir saída de agente por padrão, sem plugin nativo
embutido (ele é R3, separado). Essas linhas ficam **NOT_IN_SCOPE** — não são
`UNSUPPORTED` nem rejeição de produto.


Artefatos deste ciclo construídos no commit `e13f847`; o commit que contém este parágrafo é posterior e só altera documentação.
