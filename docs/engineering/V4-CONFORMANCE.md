# Conformidade com o GOAL MASTER V4

Estado real do projeto contra os requisitos do V4, item por item, com evidência.
Taxonomia do V4: **PASS** · **FAIL** · **BLOCKED_BY_EXTERNAL** · **UNSUPPORTED** ·
**NOT_RUN** · **NOT_IN_SCOPE**. Nenhum estado diferente de PASS equivale a
aprovação. Sem evidência de execução, é NOT_RUN.

Os snapshots históricos abaixo são preservados para rastreabilidade. A verificação corrente
deste branch é a seção abaixo; o HEAD é verificável por `git rev-parse HEAD`.
<!-- current-head: branch-tip; current-ci: workflow -->

## Verificação corrente — encerramento do PR #3 — 2026-12-13 — HEAD da branch (`current-head: branch-tip`)

Esta seção supersede os snapshots abaixo. O HEAD está na branch
`codex/bridge-goal-continuity-v4`, no PR [#3](https://github.com/LMPrado-DZ23/ai-bridge/pull/3),
sem merge na `main`.

| Item | Estado | Evidência |
|---|---|---|
| Suite final | **PASS** | `scripts/release_check.py --with-tests` → **1414 passed, 2 skipped, 0 failed** |
| Smoke nativo | **PASS local** | `desktop_smoke.py` sem perfil explícito → exit 0; lifecycle, geometria e tray |
| E2E de provedor | **PASS local** | `ui_form_e2e.py` → catálogo, 2 modelos, conexão local e persistência |
| E2E de Agentes | **PASS local** | `agents_screen_e2e.py` → foco de teclado, 30 cartões e sem overflow |
| Candidato Windows | **PASS local** | `release_check.py` → hashes, SBOM (192), portátil, wheel e NSIS; instalação/desinstalação silenciosa da RC passou |
| CI do SHA atual | **PASS quando associado ao HEAD** | `gh run list --branch codex/bridge-goal-continuity-v4`; filtrar `headSha` e exigir `success` |
| Live Claude/API e continuidade completa | **BLOCKED_BY_EXTERNAL** | sessão/autorização e consumo controlado dependem do ambiente do operador |
| DPI 100/125/150/200, SmartScreen, assinatura e máquina limpa | **NOT_RUN/BLOCKED_BY_EXTERNAL** | exigem host/certificado externos |

### Decisão de aceite do PR #3

**ENGINEERING_COMPLETE.** O núcleo de engenharia, documentação, pacote Windows e CI
estão encerrados. `WINDOWS_BETA_READY` e `RELEASE_READY` não são declarados: falta
fluxo live autorizado e validação externa do Windows. Não há FAIL de engenharia aberto;
os itens restantes são dependências externas ou autorização de publicação.

## Verificação corrente — 2026-12-12 — HEAD da branch

| Item | Estado | Evidência |
|---|---|---|
| E2E da tela Agentes | **PASS parcial** | `scripts/agents_screen_e2e.py` → exit 0; foco `btn-agents`, `aria-busy=false`, 30 cartões, estados de autenticação/teste separados e `overlaps=true` |
| E2E do formulário de provedor | **PASS** | `scripts/ui_form_e2e.py` → exit 0; catálogo, 2 modelos descobertos, conexão OK e salvamento/remoção concluídos |
| Teclado e layout mínimo | **PASS parcial** | foco de navegação e largura sem overflow verificados em pywebview 760×900 e viewport Playwright 800×600/1024×768/1440×900; snapshots e métricas em `.codex-run/g6-ui-2026-12-12/`; matriz DPI nativo 100/125/150/200 e contraste WCAG ainda não medidos |
| Instalador upgrade/rollback | **PASS** | `.codex-run/installer-cycle-2026-12-12/upgrade-rollback.json`; `0.9.0 → 1.0.0 → 0.9.0`, uninstall exit 0 e digest de configuração preservado |
| CI do HEAD | **PASS** | workflow CI associado à branch tip; confirme o SHA/run com `git rev-parse HEAD` e `gh run list --commit HEAD` |
| Release | **NOT_RELEASE_READY** | live de clientes/provedores, DPI/contraste, máquina limpa externa, assinatura/SmartScreen e desktop Linux/macOS continuam pendentes |

## Verificação corrente — 2026-12-05

| Item | Estado | Evidência |
|---|---|---|
| Branch/HEAD | **PASS** | `codex/professional-v2` / `git rev-parse HEAD` |
| Suite local | **PASS** | `pytest tests -q` → **1353 passed, 2 skipped**; cobertura integral de linhas 84,1% e módulos críticos nos limiares do contrato |
| CI remoto | **PASS** | run associado ao HEAD → lint, package e matrizes Windows/macOS/Ubuntu success |
| Fallback web | **PASS** | `/healthz` 200; página autenticada 200/39011 bytes |
| Auditoria independente | **PASS** | revalidação independente confirmou o HEAD `fcaa125`; parecer em `evidence/G10/independent-audit-fcaa125.md` |
| Release | **NOT_RELEASE_READY** | OAuth/live, janela nativa, instalação limpa Windows, assinatura e resiliência quantitativa ainda pendentes |
| Cursor CLI | **PASS parcial** | launcher versionado resolvido sem shell; autenticação/live continuam não homologados |
| Qoder CLI | **PASS parcial** | `~/.qoder/bin/qodercli/qodercli.exe` descoberto fora do `PATH`, versão `1.1.106`; autenticação/live continuam não homologados |

Os artefatos privados desta verificação são identificados pelo HEAD acima; os hashes e
comandos estão em `.codex-run/2026-12-05/` (diretório local ignorado, sem segredos).

Atualizado em 2026-11-30, HEAD histórico `024970b` (build) / `859472a` (docs).
Verificado no HEAD `fd28842` (branch `feat/agent-orchestration`). O commit que
contém este parágrafo é posterior e só altera documentação: os SHAs citados acima são os
que importam para os artefatos (`024970b`, build) e para os próprios documentos
(`859472a`). (branch `feat/agent-orchestration`, PR #2).
Cada linha de gate abaixo cita o comando e a saída observados **nesta** sessão; o que não
foi executado aqui está `NOT_RUN` ou `BLOCKED_BY_EXTERNAL`, nunca `PASS`.

---

## Gates globais (G1–G10)

| Gate | Estado | Evidência |
|---|---|---|
| **G1 regressão** | **PASS** | `pytest tests -q` → **608 passed, 1 skipped**; CI run do HEAD com 8/8 jobs `success` (ubuntu/windows/macos × py3.10/3.12, lint, package) |
| **G2 segurança** | **PASS** | 18 defeitos corrigidos em 8 revisões (`REVIEW-2026-11-29.md`); gate de execução fail-closed (`execution_policy` 100% coberto); credenciais 0600; CSRF fechado no proxy; sem `shell=True` (teste de contrato) |
| **G3 execução** | **PASS** mecânica · **BLOCKED_BY_EXTERNAL** homologação | fila/lease/heartbeat/recovery/cancelamento confirmado/backpressure testados (`test_supervisor.py`, `test_process_runner.py`); execução ao vivo pelo app bloqueada por ACL do host (`HOMOLOGATION.md`) |
| **G4 MCP** | **PASS** | interop com `ClientSession` do SDK oficial por stdio; 11 ferramentas `bridge_*`, incluindo chamada real de `bridge_results_list`/`get`/`delete`; stdout só protocolo |
| **G5 adaptadores** | **PASS parcial** | Codex e Claude Code com versão, `--help` e flags observados; Cursor/Gemini/OpenCode `unavailable`; Copilot descoberto mas offline. Demais P0 sem CLI instalada → **BLOCKED_BY_EXTERNAL** |
| **G6 UX** | **PASS** DOM / **BLOCKED_BY_EXTERNAL** janela nativa | telas Agentes e Tarefas verificadas em DOM real (incluindo auto-refresh com relógio); pywebview não inicia neste host (`TROUBLESHOOTING.md`) |
| **G7 distribuição** | **PASS** testes · **BLOCKED** homologação de instalação | artefatos PyInstaller/NSIS reconstruídos e smoke portable PASS; instalação limpa/upgrade/assinatura ainda não homologados |
| **G8 documentação** | **PASS** | README (PT + EN), CONTRIBUTING, SECURITY, CHANGELOG, `docs/engineering/*` (baseline, arquitetura, roadmap, auditoria, matriz, progresso, política, homologação, revisão), limites honestos |
| **G9 GitHub** | **PASS** | 42 commits publicados, PR #2 draft atualizado, CI verificado a cada push (runs consultados, não presumidos) |
| **G10 manutenção** | **PASS** | contratos versionados (`adapter/v1`, `capabilities/v1`, `run/v1`, `policy/v1`, `agents/v1`, `jobs/v1`, `mcp/v1`), migração de schema do store, rollback documentado (revogar política, desinstalar gateway) |

**Nenhum gate crítico está FAIL.** O que impede “production-ready” hoje é
homologação ao vivo (G3/G5) e instalador (G7) — ambos por pré-requisito externo.

---

## Ciclo A/UX0 — F0, F1 e descoberta

| Requisito | Estado | Evidência |
|---|---|---|
| Baseline, threat model, comparação main/branch | **PASS** | `BASELINE.md`, `SECURITY_AUDIT.md` |
| Riscos críticos/altos do gateway, credenciais, runner e persistência | **PASS** | F1 + achados 1–18 em `REVIEW-2026-11-29.md` |
| Tela Agentes somente leitura, acessível por teclado, sem spinner infinito | **PASS** | `tests/test_agent_registry.py` (21), `test_ui_agents.py` (16), DOM real |
| Estados instalado/autenticado/conectado/testado nunca confundidos | **PASS** | vocabulário separado em `agent_registry`; teste de contrato do payload |
| Execução mutável bloqueada até existir gate | **PASS** | `EXECUTION_POLICY.md`; fail-closed testado |
| Cobertura ≥90% nos módulos críticos | **PASS** | `execution_policy` 100%, `agent_registry` 98%, `workflow` 95%, `runtime` 94%, `review` 93%, `supervisor` 93%, `context_exchange` 93%, `agent_jobs` 92%, `consensus` 90%, `workspaces` 90%, `process_runner` 90% |

---

## Ciclo B — F2 (adapters), F3 (supervisor), F4 (CLI + MCP)

| Requisito | Estado | Evidência |
|---|---|---|
| Adaptadores P0 com descoberta segura, versão, capabilities reais | **PASS** parcial | `adapters/*`; shim Windows resolvido sem executar `.cmd/.bat/.ps1`; flags só do `--help` real |
| Prompt fora do `argv` quando suportado | **PASS** | modo `review`/`delegate` usam stdin (`-`); teste `test_prompt_is_delivered_on_stdin_and_not_on_argv` |
| Roteamento com **fallback opt-in** (V4 §preservar) | **PASS** | `proxy._post_json_resilient` consulta `routing.resolve_order`/`attempts_allowed`; padrão continua **uma** tentativa, fallback exige `routing.allow_fallback` na config e só ocorre em falha transitória (5xx/429/timeout), **nunca** em 4xx |
| Sem `shell=True`, sem flags de bypass | **PASS** | `FORBIDDEN_FLAGS` + testes; varredura textual em vários módulos |
| SQLite com migrações, WAL, concorrência, backpressure, idempotência, retenção | **PASS** | `agent_jobs` + `test_supervisor.py`, `test_f1_hardening.py`, `prune` |
| Lease/heartbeat, worker morto, recovery, cancelamento confirmado | **PASS** | batimento por job; `reclaim_expired`; `cancel_requested → cancelled` só após confirmação |
| Não fingir recuperação de prompt não persistido | **PASS** | job órfão vira `failed`/`interrupted`, nunca reexecutado |
| MCP stdio com SDK oficial, read-only por padrão | **PASS** | `tests/test_mcp_server.py` (2, com interop real) |
| Ferramentas mínimas `bridge_*` (health, list_agents, submit_job, job_status, job_result, cancel_job) | **PASS** | 8 ferramentas, incl. `agent_capabilities` e `jobs_list` |
| Execução exige política + autorização fora do conteúdo do modelo | **PASS** | `runtime.submit` exige `approved=True` e política habilitada |
| CLI com help, JSON, exit codes | **PASS** parcial | `doctor`, `agents list`, `jobs …`, `mcp serve`; faltam `providers list`, `delegate`, `review`, `consensus`, `workflows`, `workspace`, `setup`, `uninstall` (ciclo C) |
| Testes de concorrência, crash, timeout, cancelamento, limites | **PASS** | 25 testes de supervisor + 13 de runner |

### Aceite de B conforme o V4

O V4 (§DoD B) permite: *“Se todos P0 sem credenciais, aceite apenas núcleo
offline verificado e marque homologação bloqueada; não declare produto pronto.”*

É exatamente o estado: **núcleo offline verificado; homologação ao vivo
BLOCKED_BY_EXTERNAL**. Não declaro produto pronto.

---

## Requisitos de interface (13 telas do V4 §“Requisitos da nova interface”)

| # | Tela | Estado |
|---|---|---|
| 1 | Visão geral (status real) | **PASS** (pré-existente, preservada) |
| 2 | Destinos | **PASS** (pré-existente) |
| 3 | Provedores | **PASS** (pré-existente) |
| 4 | Agentes | **PASS** (ciclo A) |
| 5 | Tarefas | **PASS** (UX1): fila, estados, cancelamento, auto-refresh |
| 6 | Delegar/orquestrar | **PASS** parcial: prévia + aprovação; execução depende de política/host |
| 7 | Revisões | **PASS**: tela com análise de findings (dedup + verificação de linha) e consenso, mais CLI equivalente |
| 8 | Sessões e contexto | **PASS parcial**: handoff portátil versionado com redaction, hash, limite e consentimento de destino (`context_exchange.py`, CLI `handoff export/validate`). Importação nativa de sessão segue fora do escopo |
| 9 | Workflows/consenso | **PASS**: tela Workflows valida o DAG e mostra ondas; consenso na tela Revisões. Acompanhamento de execução real fica para quando a execução estiver habilitada |
| 10 | MCP (painel) | **PASS parcial**: painel mostra servidor embutido, 11 ferramentas e estado do SDK; registro de servidores externos (client manager) não está implementado e o V4 proíbe executá-los automaticamente |
| 11 | Workspaces | **PASS parcial**: cadastro validado, estado git somente leitura (branch, sha, dirty, worktrees) e seletor nas telas; diffs na UI e criação de worktree ficam para depois |
| 12 | Segurança (política na UI) | **PASS** parcial: motivo visível + `EXECUTION_POLICY.md`; editor de política é F6 |
| 13 | Monitoramento/Logs/Configurações | **PASS** (pré-existentes, preservadas) |

---

## Ciclo C — F5 (fatia 1: context exchange)

| Requisito do V4 | Estado | Evidência |
|---|---|---|
| Formato portátil versionado (objetivo, decisões, base SHA, arquivos, diff, testes, pendências, referências) | **PASS** | `ai_bridge.handoff/v1` em `context_exchange.py` |
| Limite de tamanho | **PASS** | 256 KB de payload, 128 KB de diff com `diff_truncated` explícito |
| Hash e validação | **PASS** | sha256 do JSON canônico; `validate` recusa conteúdo alterado |
| Redaction | **PASS** | chaves `sk-`/`sk-ant-`/`ghp_`/AWS, Bearer, chave privada, `token=…`, URL com credencial; home vira `~` |
| Consentimento de destino | **PASS** | `for_destination(..., consent=True)` + allowlist; destino novo re-assina o hash |
| Não copiar histórico/sessão | **PASS** | só os campos declarados; nenhuma leitura de sessão de CLI |
| Review com findings estruturados (severity, file, line, evidence, remediation, confidence) | **PASS** | `ai_bridge.review/v1` em `review.py`; sinônimos PT/EN normalizados |
| Deduplicação de findings | **PASS** | impressão digital + similaridade (≥0,85, linhas a ≤2 de distância); mantém a maior gravidade/confiança e registra `merged_from` e origens |
| Verificação de linhas e evidências | **PASS** | `verified` / `line_out_of_range` / `missing_file` / `escapes_workspace` / `unreadable` — nunca descarta |
| Adversarial review independente | **PASS** | `ai_bridge.consensus/v1`: identifica revisores, recusa duplicado, exige ≥2 independentes |
| Consenso com divergências e confiança | **PASS** | `divergences` nomeia pares e vereditos; `consensus_confidence` é a menor entre quem votou |
| Maioria não substitui testes / achado crítico prevalece | **PASS** | veredito dividido é `divergent` (nunca aprovado); achado crítico reprova mesmo com aprovação unânime |
| Sem auto-merge | **PASS** | `auto_merge` sempre `false`, `requires_human_approval` sempre `true`; `validate_result` recusa `auto_merge: true` |
| Consenso (opiniões independentes, divergências, sem auto-merge) | **PASS** | `ai_bridge.consensus/v1` + CLI |
| Workflow declarativo com DAG acíclico, dependências e ondas | **PASS** | `ai_bridge.workflow/v1`; ciclo e profundidade detectados |
| Sem eval / execução arbitrária | **PASS** | chaves `command`/`shell`/`eval`/`run`/`script` recusadas; nada executa |
| Retry limitado só com idempotência | **PASS** | `retries > 0` exige `idempotent: true`; senão erro |
| Estados explícitos, dependência quebrada bloqueia | **PASS** | `pending/running/succeeded/failed/blocked/skipped`; falha bloqueia dependentes |
| Stop-gate opt-in com limite de iterações | **PASS** | `stop_reason` para por limite, consenso ou conclusão |
| Limites de concorrência/tentativas/profundidade/tarefas | **PASS** | 8 / 3 / 8 / 50, validados |

## Cobertura medida (2026-11-30, `--cov=ai_bridge`)

| Módulo | Cobertura | Observação |
|---|---|---|
| `execution_policy.py` | **100%** | gate de execução |
| `agent_registry.py` | **98%** | |
| `workflow.py` | **95%** | |
| `runtime.py` | **94%** | |
| `review.py` | **93%** | |
| `supervisor.py` | **93%** | |
| `context_exchange.py` | **93%** | |
| `agent_jobs.py` | **92%** | |
| `consensus.py` | **90%** | |
| `workspaces.py` | **90%** | |
| `adapters/process_runner.py` | **90%** | |
| `mcp_server.py` | **82%** | linhas restantes são `main()` (stdio) e ramos sem SDK |
| `cli.py` | **0% (por artefato)** | exercitado por ~25 testes de **subprocesso**; o coverage não segue processos filhos |
| total do pacote | 77% | inclui módulos legados (proxy, oauth) sem teste unitário |

**Exceções justificadas**: `cli.py` e a entrada do `mcp_server` só rodam em
subprocesso — a evidência está nos testes de interop e de CLI, não na métrica
in-process. `mcp_server` subiu de 29% para 82% quando os handlers deixaram de ser
closures e passaram a funções de módulo testáveis em processo.

## Requisitos de entrega

| Item | Estado |
|---|---|
| RC e instruções de publicação | **PASS**: `docs/RELEASE.md`; wheel validado com `twine check` |
| Merge/release estável | **NOT_RUN** — depende de autorização explícita |
| Instalador NSIS | **PASS local / BLOCKED externo**: `makensis` gerou o instalador e o smoke de instalação/desinstalação passou; matriz Win10/Win11 e assinatura seguem pendentes |
| Não alterar outros repositórios | **PASS**: nenhum outro repo tocado |

---

## O que falta para “production-ready” (honesto)

1. **Homologação ao vivo** de execução num host com home gravável (G3/G5).
2. **Instalador Windows** construído e testado (G7).
3. **F5/F6** (revisões, consenso, workflows, painel MCP, workspaces) — ciclo C,
   que exige seleção explícita do operador.

Nada disso é código pendente no escopo autorizado; são pré-requisitos externos e
fases de um ciclo que o próprio V4 reserva para nova invocação.


## Fase final — matriz de gates (2026-11-30, HEAD `024970b` (build) / `859472a` (docs))

Evidência desta sessão: `pytest tests -q -rs` → **1102 passed, 2 skipped** (skips POSIX
já justificados em `SKIPPED_TESTS.md`); CI do commit `b3354f8` verde.

| Gate | Estado | Evidência observada nesta sessão |
|---|---|---|
| **G1 regressão** | **PASS** | `pytest tests -q -rs` → 1102 passed, 2 skipped. 11 testes de regressão novos nesta sessão fechando os três defeitos abertos |
| **G2 segurança** | **PASS** | três defeitos de segurança/sigilo fechados com teste: callback OAuth fora de loopback no ramo de porta 0 (era aceito), cookie órfão no keyring após remover provedor, `api_key` de arquivo importado sendo gravada em `config.json` |
| **G3 execução gateada** | **PASS** mecânica · **BLOCKED_BY_EXTERNAL** homologação | política fail-closed e `runtime.submit` com `approved=True` continuam cobertos; execução ao vivo falha com `permission` (ACL de `~/.codex` neste host) |
| **G4 MCP** | **PASS** | `test_mcp_server.py` (interop com ClientSession do SDK) na suíte verde; painel MCP respondeu com SDK 2.3.0 e transporte stdio |
| **G5 orquestração** | **PASS** | handoff, revisão, consenso, DAG e workspaces verdes; na UI, Workflows validou DAG (2 ondas) e Revisões analisou findings, ambos pelo clique |
| **G6 UX** | **PASS (DOM)** · **BLOCKED_BY_EXTERNAL** (janela nativa) | 10 superfícies navegadas no Chromium em modo navegador; 0 erros de console; caminho de erro de Workflows e Revisões conferido; caminho feliz idem. pywebview não sobe neste host |
| **G7 distribuição** | **PASS** pacote · **BLOCKED_BY_EXTERNAL** instalador | portátil/wheel/sdist/SBOM/checksums reconstruídos no `024970b`; `makensis` ausente → instalador não construído |
| **G8 documentação** | **PASS** | V4-CONFORMANCE, PARITY, RELEASE_CANDIDATE, HOMOLOGATION, SKIPPED_TESTS e TROUBLESHOOTING atualizados para este HEAD |
| **G9 GitHub** | **PASS** | commits na `feat/agent-orchestration`, PR #2 atualizado por push, CI consultado (não presumido) |
| **G10 publicação** | **BLOCKED_BY_EXTERNAL** | PyPI 404; exige autorização do proprietário |
| **G11 homologação ao vivo** | **NOT_RUN** | nenhum agente executado até o fim neste host (ACL de home/`%TEMP%`); nenhuma chamada real de inferência foi feita |

### Por agente — medido com `agent_registry.discover` neste host

Quatro colunas independentes; PASS numa não preenche as outras.

| Agente | Implementação | Instalação | Autenticação | Homologação ao vivo |
|---|---|---|---|---|
| Codex | adaptador (`delegate`, `review`) | **sim** — `codex-cli 0.172.0` (node-shim) | sessão OAuth presente (expira 2026-12-09) | **BLOCKED_BY_EXTERNAL** (ACL de `~/.codex`) |
| Claude Code | adaptador (`delegate`) | **sim** — `2.1.332` (nativo) | sessão OAuth presente (expira 2026-12-01 00:28) | **BLOCKED_BY_EXTERNAL** |
| GitHub Copilot CLI | adaptador existe | **sim** — `GitHub Copilot CLI 1.0.117` | **desconhecida** (não testada) | **NOT_RUN** |
| Gemini CLI | adaptador existe | **sim** — `0.71.1` | **desconhecida** | **NOT_RUN** |
| OpenCode | adaptador existe | **sim** — `1.19.6` | **desconhecida** | **NOT_RUN** |
| Cursor CLI | adaptador existe | **parcial** — `cursor-agent.CMD` presente, mas `wrapper_rejected` (shim de shell sem destino executável) | não aplicável | **UNSUPPORTED** para lançar (wrapper recusado) |
| Aider · Qwen · REA Agents · Mistral Vibe · Kimi | descoberta only | **sim** — `0.86.2` · `0.29.1` · `6.10.1` · `3.1.5` · `2.8.1` | desconhecida | **NOT_RUN** |
| Qoder · Windsurf · Amp · Cline · Continue · Grok · Crush · Goose | descoberta only | **não** (comando ausente) | não aplicável | não aplicável |

**Divergência registrada:** a orientação recebida supunha Cursor, Gemini e OpenCode “sem
binário”. Medido: Gemini e OpenCode estão instalados e com versão lida; Cursor tem binário
mas é wrapper de shell recusado. Copilot sai com versão, não com 127. Nenhum deles foi
chamado de autenticado ou homologado.


## R1 — autenticação do proxy (2026-11-30, `92b76cf`)

| Critério de aceite | Estado | Evidência |
|---|---|---|
| Requisição sem credencial é recusada | **PASS** | `401 missing` em `/v1/messages` com `WWW-Authenticate: Bearer` |
| Credencial inválida recusada | **PASS** | `401 invalid` |
| Credencial revogada recusada | **PASS** | `401 revoked` (revogação por nome ou id) |
| Credencial expirada recusada | **PASS** | `401 expired` |
| Permissão insuficiente recusada | **PASS** | `403 insufficient_scope` em `/v1/models` com token só de `inference` |
| Credencial válida aceita | **PASS** | passou do gate para o upstream |
| Isolamento entre clientes | **PASS** | revogar A não afeta B; escopo não vaza |
| Instalação facilitada das CLIs | **PASS** | `AgentSpec.install/login` com comandos copiados da doc oficial (23 de 26 CLIs); script remoto só para copiar; execução com argv fixo, `shell=False`, sem elevação e após confirmação; exit 0 do instalador não marca instalado |
| Nenhum segredo em log/arquivo | **PASS** | cofre guarda `sha256(salt+token)`; segredos de cliente e chave de resultados ficam restritos ao dono por ACL (`fs_security`, verificado), e são apagados se a restrição falhar |
| Rate limit | **PASS** | `429` com `Retry-After` |
| Replay | **PASS** | `X-Bridge-Nonce` repetido → `401 replay` |
| CSRF / DNS rebinding | **PASS** | `Origin` de navegador → `403`; `Host` não-local → `403` (checagens pré-existentes, agora cobertas junto do token) |
| Homologação por cliente (Claude Code, Claude Desktop, Codex) | **NOT_RUN** | exige request real de cada cliente com o token |


## R2 — resultados opcionais (2026-12-01)

| Critério de aceite | Estado | Evidência |
|---|---|---|
| Consentimento explícito | **PASS** | `save(..., consent=True)` + `settings.results.enabled`; sem um deles, `ConsentRequired` |
| Persistência desabilitável | **PASS** | padrão desligado; `ai-bridge results enable --off` desliga |
| Retenção configurável | **PASS** | `retention_days` por config e `ttl_days` por item; purga na gravação/leitura |
| Redação de segredos | **PASS** | `context_exchange.redact` antes de cifrar; `redacted` registrado; exportação redige de novo |
| Limite de armazenamento | **PASS** | cota total + limite por item; cota cheia recusa (`quota`) |
| Controle de acesso | **PASS** | CLI como usuário do SO; escopo `results:read` criado e ligado à rota `/v1/results` |
| Exclusão individual e em lote | **PASS** | por id, `--older-than`, `--all`; sem escopo → exit 2 |
| Criptografia quando aplicável | **PASS** | AES-GCM, chave 0600 fora do banco; texto claro não aparece no arquivo |
| Recuperação após reinício | **PASS** | SQLite reaberto; teste relê o conteúdo após nova conexão |
| Exportação segura | **PASS** | `export` com redação e `sha256`; CLI grava arquivo |
| Consultável por desktop/CLI/MCP | **PASS** | CLI `results`, cartão na tela Tarefas e 3 ferramentas MCP (list/get/delete) |
| Diferenciação dos tipos de sessão | **PASS** | `ai-bridge/session_kinds.py` + `ai-bridge sessions kinds [--agent]`: nativa, supervisor, handoff e nova execução, cada uma com `proven` e a regra de que reconstrução nunca é rotulada como nativa |
| Retomada **nativa** de sessão | **NOT_RUN** | exige suporte oficial declarado pelo agente e execução comprovada; `for_agent()` responde `native_resume: false` com o motivo |


## R3 — plugin do Claude Code (2026-12-01)

| Critério de aceite | Estado | Evidência |
|---|---|---|
| Integração opcional e separada do app | **PASS** | `ai_bridge/claude_plugin.py`; o app não depende dele |
| Comandos com paridade ao `codex-plugin-cc` | **PASS (gerado)** | 11 arquivos Markdown: setup, doctor, status, result, cancel, delegate, review, adversarial-review, consensus, rescue, transfer |
| Sem duplicar o núcleo | **PASS** | comandos chamam `ai-bridge`; teste falha se aparecer lógica de orquestração no plugin |
| Cada comando resolve na CLI | **PASS** | teste percorre os 11 comandos e roda `ai-bridge <verbo> --help`; foi assim que `jobs submit` (do `delegate`) apareceu faltando e foi implementado |
| Usa o núcleo por CLI/MCP/API | **PASS** | wrappers da CLI + `.mcp.json` com `ai-bridge mcp serve` |
| Hooks de ciclo de vida | **PASS (gerado e validado)** | variante `--hooks` passa no `claude plugin validate`; os comandos dos hooks foram executados (`doctor --quiet` → 0 silencioso, `gate check --stop-hook` → 0) |
| Review gate opt-in com limites | **PASS** | `max_iterations`, `timeout_seconds`, `budget_tokens`, `interruptible: true` |
| Instalação e remoção em ambiente descartável | **PASS** | idempotentes; recusa sobrescrever/remover o que não é nosso |
| Validação pelo host (`claude plugin validate`) | **PASS** | `ai-bridge plugin validate`: **Validation passed**, sem erro nem aviso; controle negativo (manifesto inválido) reprova com o erro do host |
| Execução real dentro do Claude Code | **NOT_RUN** | exige sessão do host com a CLI no PATH |


## R4 — integração universal de agentes (2026-12-01)

| Critério de aceite | Estado | Evidência |
|---|---|---|
| Descoberta | **PASS** | `agent_registry.discover` (19 conhecidos, 12 instalados nesta máquina) |
| Diagnóstico e versão | **PASS** | versão lida do próprio binário, com cache por versão |
| Matriz de capacidades por agente e versão | **PASS** | `agents matrix`: 19 linhas, 11 instaladas, 6 com lançamento, 2 com adaptador |
| Não inventar flags | **PASS** | capacidade só vira `true` quando a flag aparece no `--help`; senão `unknown` |
| Agente não instalado ≠ incompatível | **PASS** | linha `installed: false` sem `UNSUPPORTED` |
| Separação inferência × agente autônomo | **PASS** | DeepSeek continua provedor de inferência; não é listado como agente |
| Adaptadores novos (copilot/opencode/qwen/kimi) | **PASS (plano)** | `delegate` planejado a partir da flag observada; recusa quando a flag desaparece; execução real segue BLOCKED_BY_EXTERNAL |
| Execução real por agente | **BLOCKED_BY_EXTERNAL** | ACL do host para escrita em `~/.codex` |


## R5 — homologação real (2026-12-01)

| Critério de aceite | Estado | Evidência |
|---|---|---|
| Roteiro por agente com versão e hash | **PASS** | `ai-bridge homologate run`; relatório em `docs/engineering/homologation/2026-12-01.json` |
| Testes offline sem custo executados | **PASS** | 11 agentes instalados: descoberta, versão, sha256 do binário, help, viabilidade do plano |
| Nada declarado homologado sem execução real | **PASS** | `homologados=0`; bloqueios com motivo nominal |
| Execução real por agente | **BLOCKED_BY_EXTERNAL** | política autoriza `codex`/`claude` e exige aprovação por pedido; host sem escrita em `~/.codex` |
| Inferência real | **NOT_RUN** | exige cota autorizada pelo proprietário |


## R6 — desktop e distribuição (2026-12-01)

| Critério de aceite | Estado | Evidência |
|---|---|---|
| Causa raiz do pywebview investigada | **PASS** | runtime .NET Desktop instalado e smoke nativo local executado; demais plataformas continuam separadas |
| Diagnóstico exposto ao usuário | **PASS** | `ai_bridge/desktop_probe.py` + campo `desktop` no `doctor`; sonda marca `tested: false` |
| Telas, formulários e estados | **PASS (DOM)** | 10 telas + cartões Acesso ao proxy (R1) e Resultados (R2), exercitados com screenshot; smoke nativo local PASS, screenshots/DPI/acessibilidade finais pendentes |
| Portátil, wheel, sdist, SBOM, SHA-256 | **PASS** | `scripts/build_release_candidate.py` (a reconstruir no SHA final) |
| Instalador Windows NSIS | **PASS local / BLOCKED externo** | `makensis` encontrado; instalador instalado/desinstalado em sandbox; Win10/Win11, assinatura e SmartScreen pendentes |
| Atualização e desinstalação em ambiente descartável | **PASS** | venv novo: reinstall preserva `config.json` (sha256 idêntico) e uninstall remove o pacote preservando o config |
| Rollback para versão anterior | **PASS** | ciclo 0.9.0 → 1.0.0 → 0.9.0 (rollback) → 1.0.0 em venv descartável, com `config.json` preservado byte a byte em todas as transições |
| Desktop Linux e macOS | **NOT_RUN** | CI roda pytest; o app não foi aberto nesses sistemas |


## R7 — release estável: checklist verificável (2026-12-01)

Comando: `.\\.venv\\Scripts\\python.exe scripts\\release_check.py` (ou `--json`).
No CI roda `scripts/release_check.py --ci` a cada push/PR, como passo **bloqueante**: ele
confere a única coisa que o runner pode provar (tag no HEAD e documentos citando o build),
e foi assim que a deriva de documentação passou a ser pega automaticamente.
O script **mede** repositório, artefatos e publicação; item que depende do proprietário
nunca vira PASS. Build dos artefatos: `e13f847`.

| Item | Estado | Detalhe |
|---|---|---|
| branch correta | **PASS** | `feat/agent-orchestration` |
| árvore limpa | **PASS** | verificado após o commit |
| nenhuma tag no HEAD | **PASS** | sem tag apontando para o trabalho |
| hashes dos artefatos | **PASS** | 4 arquivos conferidos contra `SHA256SUMS.txt` |
| smoke do portátil | **PASS** | o checklist extrai o zip e roda o CLI de dentro dele: `doctor --json` (versão, `secrets`, `desktop`), `sessions kinds --json` (4 tipos) e `auth status` — 4 checagens |
| conteúdo do wheel | **PASS** | 69 arquivos; os 8 módulos do release presentes, `cryptography` nas dependências e `entry_points` gerado |
| SBOM | **PASS** | 102 componentes |
| docs citam o build | **PASS** | V4, RC, PARITY e PRODUCT_COMPLETION |
| CI verde no HEAD | **PASS** | conclusão `success` |
| nada publicado nesta sessão | **PASS** | release `latest` é pré-existente (2026-10-28) e a tag segue em `86f7895` |
| pytest local | **PASS** | suíte corrente: 1353 passed, 2 skipped; cobertura integral 84,1% de linhas; detalhes em `.codex-run/2026-12-05/coverage-dfd3961.json` |
| janela nativa | **PASS smoke / BLOCKED UX completo** | lifecycle nativo local passou; screenshots, DPI, teclado e acessibilidade ainda não concluídos |
| instalador NSIS | **PASS smoke / BLOCKED matriz** | `makensis` gerou o instalador e instalação/desinstalação passaram; Win10/Win11, assinatura e SmartScreen pendentes |
| desktop Linux/macOS | **NOT_RUN** | pytest verde não homologa app |
| execução real de agente | **BLOCKED_BY_EXTERNAL** | política + aprovação por pedido |
| autorização de publicação | **BLOCKED_BY_EXTERNAL** | decisão do proprietário |

**O script imprime `pronto para publicar: não`** enquanto existir qualquer item
NOT_RUN/BLOCKED_BY_EXTERNAL — e isso é o estado correto hoje.
