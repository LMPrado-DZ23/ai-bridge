# PROGRESS — checkpoint do ciclo A/UX0

Última atualização: 2026-11-29 (máquina Windows 11, Python 3.12.10).

## Identificação

| Campo | Valor |
|---|---|
| Ciclo / fase | **A/UX0** (F0 + F1 + descoberta desktop read-only) |
| Branch | `feat/agent-orchestration` |
| PR | [#2](https://github.com/LMPrado-DZ23/ai-bridge/pull/2) — draft, `MERGEABLE` |
| HEAD publicado | último commit da branch: `git log -1 --oneline` (não fixar SHA aqui, para o checkpoint não ficar autorreferente) |
| Commits desta sessão | `git log --oneline d340341..HEAD` (registry, hardening, UI+A1, docs, CI/lint, cleanup+injeção, guarda de URL) |
| Base | `d340341` |
| CI | último run da branch — `gh pr checks 2` (lint com `F` + test) |

## Comandos e resultados

| Comando | Exit | Resultado |
|---|---|---|
| `python -m pytest tests -q` (main/ZIP) | 0 | 227 passed |
| `python -m pytest tests -q` (branch `d340341`) | 0 | 235 passed |
| `python -m pytest tests -q` (final) | 0 | **497 passed** em ~38 s (inclui interop MCP) |
| `pytest --cov=agent_registry --cov=agents --cov=agent_jobs` | 0 | registry **98%**, jobs **95%**, agents **91%** (total 94%) |
| `ruff check --select E4,E7,E9,F ai_bridge/ tests/` | 0 | All checks passed (16 achados removidos) |
| `ruff format --check ai_bridge/ tests/` | 1 | 49/51 — **pré-existente** (main: 41/43); informativo no CI |
| `node --check ai_bridge/ui/app.js` | 0 | sintaxe válida |
| `PyInstaller --clean build.spec` | 0 | `dist/AI-Bridge.exe` 24,3 MB · SHA-256 `3176186C…FD25A770` |
| auditoria OSV (`querybatch`, 69 pacotes) | 0 | **0 vulnerabilidades** (após `pip 25.0.1 → 26.3`) |
| `gh pr checks 2` | 0 | lint pass, test pass |
| `scripts/agents_screen_e2e.py` (pywebview) | 1 | **BLOCKED_BY_EXTERNAL**: `pythonnet`/runtime .NET |

## Evidência de descoberta real (sanitizada)

```
codex     wrapper_rejected  C:\Users\...\npm\codex.CMD
claude    wrapper_rejected  C:\Users\...\npm\claude.CMD
cursor    unavailable       -
copilot   discovered        C:\Users\...\VS Code\bin\copilot-shim\copilot.EXE  (exit 127)
gemini    unavailable       -
opencode  unavailable       -
counts: total 6 · discovered 1 · unavailable 3 · executable 0
```

Único processo iniciado: `<cli> --version`. Nenhum prompt, token ou credencial.

## Evidência da tela (DOM real, transporte substituído)

`index.html` real carregado em Chromium com o payload real do backend injetado
no lugar de `pywebview.api` (o runtime pywebview não inicia nesta máquina):

```
focused=btn-agents  aria_current=page  busy=false  cards=6  no_overflow=true
badges: wrapper bloqueado ×2, não encontrado ×3, instalado ×1
claims: "autenticação: desconhecida · conectado: n/a · não testado" (6x)
notes:  "versão: erro ao executar — exit 127" (copilot)
falha forçada -> error_visible=true, busy=false  (nunca spinner infinito)
```

## Evidência de injeção (XSS)

Payload hostil em `label`, `path`, `version` e `reason`
(`<img onerror>`, `<script>`, `<svg onload>`):

```
imgs=0  svgs=0  scripts=0  window.__xss=undefined  dialogs=[]  cards=1
```

## Arquivos alterados

Novos: `ai_bridge/agent_registry.py`, `scripts/agents_screen_e2e.py`,
`tests/test_agent_registry.py`, `tests/test_ui_agents.py`,
`tests/test_f1_hardening.py`, `docs/engineering/*`.

Modificados: `ai_bridge/{agents,agent_jobs,bridge,codex,oauth_login,proxy}.py`,
`ai_bridge/ui/{index.html,app.js,app.css}`, `.github/workflows/ci.yml`,
`.gitignore`, `README.md`, `docs/AGENTS.md`.

## Achados e estado

| # | Achado | Estado |
|---|---|---|
| A1 | Preflight recusava OAuth/`env_key` | **mitigado** + 4 testes |
| S1 | Saída de agente sem limite | **mitigado** |
| S2 | Timeout não matava a árvore | **mitigado** (`terminated` confirmado) |
| S3 | Workspace sem allowlist / UNC | **mitigado** |
| S6 | Worktree não era limpo | **mitigado** (`cleanup_worktree` conservador) |
| S7 | Cancelamento inalcançável | **mitigado** |
| S8 | Job preso após crash | **mitigado** (`interrupt_stale`) |
| S9 | Sem listagem de jobs | **mitigado** (`list`) |
| S10 | SQLite sem WAL/migração | **mitigado** |
| S11 | Wrappers `.cmd/.bat/.ps1` | **mitigado** (recusa explícita) |
| XSS-1 | Saída de agente como markup | **mitigado** (teste em DOM real) |
| CI-1 | CI mutava a árvore e não rodava pyflakes | **mitigado** |
| A2 | `compat.py` declarava `responses` para Claude OAuth | **mitigado** + teste |
| A3 | `open_url`/`open_external` com allowlist por prefixo | **mitigado** (esquema+host+path) + 23 casos |
| S4 | Flags de CLI não validadas por versão | aberto — F2 (Adapter SDK) |
| S5 | Prompt em `argv` | aberto — F2 (stdin/arquivo por adaptador) |

## Decisões autônomas

- Não iniciar ciclo B/C: o V4 exige seleção explícita do operador.
- Fechar F1 por completo em vez de abrir escopo novo.
- `cleanup_worktree` nunca destrói mudanças não commitadas por padrão.
- Lint bloqueante movido para `E4,E7,E9,F`; formatação permanece informativa
  para não reformatar 49 arquivos silenciosamente.

## Distribuição PyPI (preparada, NÃO publicada)

O operador registrou um Trusted Publisher no PyPI: projeto `dz23aibridge`,
workflow `release-please.yml`, environment `pypi`. Preparado para publicar por
OIDC, **sem token no repositório**:

| Item | Estado | Evidência |
|---|---|---|
| `pyproject.toml` | criado | nome `dz23aibridge`, versão de `ai_bridge.version`, console script `ai-bridge = entry:main`, deps iguais ao `requirements.txt` (menos `pyinstaller`, que é build-only) |
| `LICENSE` | criado | MIT (o README já declarava MIT sem o arquivo) |
| `.github/workflows/release-please.yml` | criado | nome fixo exigido pelo publisher; `id-token: write`, `environment: pypi`, actions por SHA |
| `python -m build --no-isolation` | exit 0 | `dz23aibridge-1.0.0-py3-none-any.whl` (891 KB) + sdist (927 KB) |
| `twine check` | PASSED | metadados válidos |
| conteúdo do wheel | 41 arquivos | `entry.py`, `ai_bridge/agent_registry.py`, `ui/index.html`, `ui/app.js`, ícone — UI empacotada |
| nome no PyPI | livre | `GET /pypi/dz23aibridge/json` → 404 |

**Publicação não executada.** Publicar no PyPI é ação pública e irreversível
(T3) e o V4 exige autorização específica de release. O gatilho fica com o
operador: push de tag `v*` (publica) ou `workflow_dispatch` com `dry_run=false`.

**Limite descoberto**: `workflow_dispatch` só é aceito se o workflow existir na
**branch padrão**. Tentativa de dry-run nesta branch:

```
gh workflow run release-please.yml --ref feat/agent-orchestration -f dry_run=true
-> HTTP 404: workflow release-please.yml not found on the default branch
```

Ou seja: para testar o pipeline sem publicar é preciso que o arquivo chegue à
`main` (merge, que exige aprovação) ou disparar por **tag** apontando para um
commit que contenha o workflow. Nenhum dos dois foi executado.

**Erro corrigido nesta sessão**: `dz23aibridge.egg-info/` entrou no commit por
`git add -A`; foi removido do índice e passou a ser ignorado (`*.egg-info/`).

**Token**: o operador colou um token do PyPI no chat, duas vezes. Não foi usado,
não foi gravado (`Select-String 'pypi-AgEI'` no repositório → 0 ocorrências) e
deve ser revogado em `pypi.org/manage/account/token/`; Trusted Publishing dispensa
token por completo.



## Ciclo B/F2 — Adapter SDK (fatia 1: lançador seguro)

Operador delegou a escolha ("você decide"); escolhido **B/F2** porque F3, UX1,
MCP e a paridade dependem de saber lançar um agente com segurança.

| Entrega | Evidência |
|---|---|
| `ai_bridge/adapters/contract.py` — contrato `ai_bridge.adapter/v1`, `LaunchPlan`/`Resolution`, capacidades começam em `unverified` | `tests/test_adapter_wrappers.py` |
| `ai_bridge/adapters/wrappers.py` — resolve shim sem shell: `.js` via `node`, `.exe` nativo, recusa ambiguidade/escape/`node` ausente/shim >64 KB | 19 testes de contrato |
| `agent_registry` integra o plano; cada agente expõe `launch{executable,via,script}` | `tests/test_agent_registry.py` (21) |
| UI mostra `via node` / `nativo` no cartão | `tests/test_ui_agents.py` (16) |

Descoberta real nesta máquina depois do F2:

```
codex    discovered  via=node-shim  codex-cli 0.171.0
claude   discovered  via=native     2.1.332 (Claude Code)
copilot  discovered  via=native     exit 127 (o shim diz "not found")
cursor   unavailable | gemini unavailable | opencode unavailable
```

Dois achados reais corrigidos no caminho: (a) `claude.cmd` aponta para um
`.exe` nativo, não para JS; (b) `codex --version` imprime um WARNING antes da
versão — a heurística passou a exigir padrão `x.y`, e um dígito solto ("arg0")
não conta mais como versão.





### F3 — fatia 2: runner real de processo

| Entrega | Evidência |
|---|---|
| `adapters/procs.py` — morte de árvore compartilhada (POSIX process group / Windows `taskkill /T`), agora usada também por `agents.py` | `tests/test_f1_hardening.py` continua verde |
| `adapters/process_runner.py` — `Popen` sem shell, prompt por stdin, leitura incremental com limite, timeout e cancelamento que encerram a árvore | `tests/test_process_runner.py` (9) |
| `make_runner` liga supervisor ↔ runner real | `test_supervisor_runs_a_real_process_end_to_end`, `test_supervisor_cancels_a_real_process_and_confirms` |

Testes com processos Python curtos (nunca um agente de IA): sucesso, exit ≠ 0,
saída truncada sem travar o filho, prompt por stdin ausente do `argv`, timeout
com término confirmado e cancelamento confirmado pelo supervisor.





### UX1 — fatia 2: política de execução e aprovação explícita

| Entrega | Evidência |
|---|---|
| `execution_policy.py` (`ai_bridge.policy/v1`): enabled, agentes, raízes, tetos, validade | `tests/test_execution_policy.py` (19) |
| `runtime.py`: única porta de execução; política → plano → supervisor | idem |
| Gate deixou de ser constante no código: sem arquivo de política, `execution_enabled=false` | `test_runtime_is_disabled_without_policy` |
| Aprovação **por pedido** (`approved=True`) + caixa "Autorizo esta execução" na UI | `test_submit_blocks_without_human_approval`, DOM real |
| Limites herdam o teto da política quando não informados | `test_submit_enqueues_only_after_policy_and_approval` |
| CLI/MCP reportam `execution_enabled` e `policy_source` | `ai-bridge doctor --json` |
| Documento de operação da política | `docs/engineering/EXECUTION_POLICY.md` |

Comprovação em DOM real, três estados: sem política (aprov. e executar
desabilitados, motivo visível) · com política (aprov. habilita, executar ainda
não) · após marcar autorização (executar habilita). Nenhum erro de console.







































## Fase final — homologação e Release Candidate (2026-11-30)

| Item | Resultado |
|---|---|
| Streaming (C23 complemento) | C25, C26, C27 corrigidos; contrato em 3 rotas; matriz por protocolo |
| Paridade `codex-plugin-cc` | matriz com 9 PASS/PARCIAL/AUSENTE por comando + 7 propriedades |
| Desktop | 10 telas + 2 sub-telas, 0 erros de console, estados de erro/vazio/carregando |
| Skips | 5 → 2 (POSIX); matriz cruzada com CI documentada |
| RC | wheel, sdist, portátil 60,7 MB, SBOM 102 componentes, SHA256SUMS |
| Instalador | **BLOQUEADO** (sem `makensis`; download portátil devolveu HTML) |
| Upgrade | 0.9.0 → 1.0.0 com config preservada (venv limpo, cwd neutro) |
| Novo défice achado e corrigido | C28: launcher sem CLI aparecia como agente disponível |

## Fase final — streaming auditado e skips reduzidos (2026-11-30)

| Achado | Correção |
|---|---|
| C25: EOF sem `finish_reason` virava `end_turn` | `error` quando não houve sinal de término |
| C26: caminho OpenAI não detectava truncamento | `data: {"error"}` antes do `[DONE]` |
| C27: exceção ia ao log sem redação | `_redact_log()` |

Skips: **5 → 2**. Os dois de symlink passaram a rodar no Windows via junction;
o de `review` exercita o guarda simulando a resolução. Os 2 restantes são POSIX e
rodam no CI; os 6 do CI são Windows-only. Inventário em
`docs/engineering/SKIPPED_TESTS.md`.

## F9 — auditoria rodada 25: gateway do Claude Desktop (2026-11-30)

Rodada **sem achado**. Cinco invariantes novos travam o comportamento que já
estava correto: idempotência do `configure`, rollback quando a gravação falha
(nenhum `appliedId` pendurado), preservação de entries de terceiros, ausência de
arquivos temporários e preservação de config corrompida.

## F9 — auditoria rodada 24: contrato de streaming (2026-11-30)

Depois de três achados da mesma família, escrevi o contrato em vez da correção
pontual: **toda resposta SSE termina em sinal terminal**, verificado nas três rotas.

| Achado | Correção |
|---|---|
| C24: `/v1/responses` com `stream: true` devolvia JSON na falha | `_sse_failure()` com `error` + `response.failed` |

## F9 — auditoria rodada 23: stream interrompido (2026-11-30)

| Achado | Correção |
|---|---|
| C23: exceção inesperada no stream de `/v1/messages` escapava do gerador e cortava a resposta sem evento terminal | `except Exception` → `event: error` |

Verificado: `chat_completions` e `_upstream_stream` já capturavam `Exception`.

## F9 — auditoria rodada 22: `/v1/chat/completions` (2026-11-30)

| Achado | Correção |
|---|---|
| C21: provedor Anthropic chamado em `/chat/completions` (não existe) | 501 com a instrução correta |
| C22: stream podia terminar sem `data: [DONE]` | terminador garantido |

## F9 — auditoria rodada 21: resposta Anthropic (2026-11-30)

| Achado | Correção |
|---|---|
| C20: argumento de ferramenta inválido virava `input: {}` e a ferramenta rodaria sem argumento | texto preservado em `_unparsed_arguments` |

Invariantes de stream verificados sem achado: eventos terminais, blocos abertos e
fechados, `stop_reason` mapeado e stream vazio não deixa o cliente pendurado.

## F9 — auditoria rodada 20: stream SSE (2026-11-30)

| Achado | Correção |
|---|---|
| C18: evento final sempre `response.completed`, mesmo truncado | `response.incomplete` derivado do status |
| C19: `response.created` vazava o texto final | `output_text: ""` até os deltas |

Terceira rodada seguida em que invariantes acham defeito que testes de caso não
pegavam.

## F9 — auditoria rodada 19: invariantes em Responses API (2026-11-30)

| Achado | Correção |
|---|---|
| C17: `finish_reason` ignorado — resposta truncada reportada como `completed` | `status` derivado (`incomplete`) + `incomplete_details` |

7 invariantes novos em `test_responses_api_unit.py` e 3 no round-trip do handoff
(digest preservado, redaction idempotente, truncamento sinalizado).

## F9 — auditoria rodada 18: invariantes de tradução (2026-11-30)

Escrevi invariantes (não casos) sobre a tradução Anthropic→OpenAI; duas falharam:

| Achado | Correção |
|---|---|
| C15: `assistant` só com `thinking` gerava mensagem **vazia** → provedor estrito recusa o pedido | turno sem conteúdo não é emitido |
| C16: `user` só com bloco sem equivalente **desaparecia** da requisição | texto explícito de omissão |

Invariantes permanentes: nenhuma mensagem emitida sem `content`/`tool_calls` e
nenhum turno do usuário perdido.

## F8 — wheel auditado e instalado limpo (2026-11-30)

| Checagem | Resultado |
|---|---|
| `.py` no wheel vs fonte | 39/39 |
| UI no wheel | 12 arquivos |
| import de todos os módulos em venv limpo | 37/37 |
| CLI no venv limpo | doctor/agents/jobs/review exit 0 |
| `mcp serve` sem o extra | exit 4 com dica, sem traceback |

Novo teste: `test_main_without_the_sdk_exits_4_with_an_install_hint` — o caminho
"sem extra instalado" não pode explodir na cara do usuário.

## F9 — auditoria rodada 17 e encerramento (2026-11-30)

Rodada sem achado: `wrappers` (shim lido, nunca executado, destino contido),
`discovery` (sem subprocesso), `dsh_import` (só leitura) e o **gate** — que se
mostrou **fail-closed** ao apagar a política, ao reescrevê-la desabilitada e ao
corrompê-la.

Os três cenários do gate viraram testes de regressão, para que uma otimização de
cache futura não o abra por acidente.

Auditoria encerrada após 17 rodadas: **14 achados** corrigidos (2 altos, 9 médios,
3 baixos) e 8 superfícies verificadas sem achado. Residual declarado: proxy local
sem token de sessão.

## F9 — auditoria rodada 16: supervisor e fila (2026-11-30)

| Achado | Correção |
|---|---|
| C14: `failed` sem motivo no reinício e na exceção interna | `failure_kind = restarted` (com "reenvie") e `internal_error` (hint limitado a 200 chars) |

Verificado correto: `cancel_requested → succeeded` é proibido e o `_finish` confere
o estado antes; job sem payload não finge recuperação; `_loop` não morre por
exceção; duas instâncias não se atropelam (900 s vs heartbeat 5 s); `claim_next` é
atômico com `BEGIN IMMEDIATE`.

## F9 — auditoria rodada 15: ponte UI e tradução (2026-11-30)

| Achado | Correção |
|---|---|
| C12: pedido malformado → 500 HTML na tradução Anthropic→OpenAI | **400** `invalid_request_error` |
| C13: destino 200 com HTML → 500 no `resp.json()` | **502** `destino respondeu 200 sem JSON` |

Prova de que a ponte não vaza segredo: chave falsa na configuração, todos os
métodos consumidos pela UI chamados, valor ausente da serialização — virou teste
de regressão (`test_state_never_returns_the_api_key`).

## F9 — auditoria rodada 14: configuração de terceiros (2026-11-30)

| Achado | Correção |
|---|---|
| C9: helpers de registro do Windows, mortos e engolindo exceção | removidos |
| C10: state do Codex gravado sem atomicidade | `temp` + `replace` |
| C11: state corrompido estourava no `disconnect` | tratado como ausente → **não remove** bloco alheio |

Verificado correto: gateway valida id e guarda o primeiro snapshot; Codex faz backup
com carimbo antes da primeira escrita e recusa bloco que não criou; `_split_root`
não deixa a remoção atingir `[profiles.*]`.

## F9 — auditoria rodada 13: OAuth single-flight (2026-11-30)

| Achado | Correção |
|---|---|
| C8: renovação de token **fora do lock** → duas threads renovam, e com refresh rotativo a segunda consome um token já usado (risco de derrubar a sessão) | lock por provedor + releitura do disco dentro da seção crítica |

Prova: 6 threads com token expirado renovam **1×** com a correção e **6×** sem
ela — o teste falha na variante sem lock. `force_refresh` continua renovando de
verdade; token válido em cache não vai à rede.

## F9 — auditoria rodada 12: superfície HTTP (2026-11-30)

| Achado | Correção |
|---|---|
| C5: `base_url` sem validação de esquema (`file://`, `ftp://`, credencial na URL) | `oauth.safe_base_url()` + exceção tipada `DestinationError` |
| C6: destino inválido devolvia 500 HTML | agora **400 JSON** `invalid_request_error` |
| C7: stream SSE sem teto de bytes | teto de **64 MiB** com evento de erro |

Confirmado correto: o proxy **não repassa cabeçalhos do cliente** (sem injeção de
cabeçalho nem sequestro de `Authorization`), host de entrada restrito a loopback e
POST com `Origin` externo recusado.

## F9 — auditoria rodada 11: injeção no terminal (2026-11-30)

| Achado | Correção |
|---|---|
| C4: `cmd.exe /k <caminho>` sem citar para as regras do cmd — `&`/`%` no caminho viravam sintaxe do shell | `_console_executable()`; branch direto monta a linha, branch `wt` fica com `list2cmdline` |

Varredura de padrões: 0 `shell=True`, 0 `os.system`, 0 `eval`/`exec`, 0 `pickle`,
0 `yaml.load`. Provas: `C:\Users\a&b\codex.exe` → `"C:\Users\a&b\codex.exe"`,
caminho simples continua sem aspas.

Três testes antigos foram atualizados ao contrato novo (a propriedade "citado
exatamente uma vez" continua testada) e o helper `_capture` deixou de coagir
argv para lista.

## F9 — auditoria dos módulos do ciclo C (2026-11-30)

Revisei os módulos que recebem entrada externa. Três achados reais, corrigidos:

| # | Achado | Correção |
|---|---|---|
| C1 | prompt sem limite; no `claude` vai em `argv` e estoura a linha de comando do Windows | limite de 64 KiB em `prepare_request` |
| C2 | `~/.ai-bridge` criado 0755 com arquivo 0600 — caminhos legíveis por outros usuários | diretório **0700** |
| C3 | `bridge_jobs_list(limit='x')` levantava exceção dentro do servidor MCP | erro claro `limite inválido` |

Sem achado: `probe_capabilities` valida contra a lista de specs; `context_exchange`
só lê `git`; `review` recusa caminho que escapa (inclusive symlink); `consensus` e
`workflow` não tocam disco.

Prova: `prepare_request('codex', 'x'*65537)` → `prompt acima de 64 KiB`, exit 0.

## F9 — auditoria de cobertura e testes em processo (2026-11-30)

| Entrega | Evidência |
|---|---|
| Handlers do MCP extraídos de closures para funções de módulo (`HANDLERS`) e registrados por `add_tool` | `ai_bridge/mcp_server.py`; interop continua verde |
| 12 testes **em processo** dos handlers (health, agents, capabilities, jobs, cancel, submit bloqueado) | `tests/test_mcp_handlers.py` |
| `build_server()` verificado com o SDK real: registra exatamente as 8 ferramentas do catálogo | `test_build_server_registers_every_catalogued_tool` |
| `mcp_server` cobertura **29% → 82%** | medido com `--cov=ai_bridge.mcp_server` |
| Teste obsoleto podado (fazia regex nos decorators antigos) | substituído pelos dois contratos acima |
| Cobertura de todos os módulos críticos ≥90%, com exceções justificadas | tabela em `V4-CONFORMANCE.md` |

## F8 — binário de CLI separado (2026-11-30)

Transformei a limitação documentada na rodada anterior em artefato funcional:

| Entrega | Evidência |
|---|---|
| `cli_entry.py` + `build_cli.spec` (`console=True`, exclui webview/tray/PIL) | `ai-bridge-cli.exe` 26,1 MB |
| Smoke real do binário: `doctor --json` **exit 0** com agentes; `workflow validate` válido **0**, inválido **1**; `jobs list` **0**; `--help` **0** | medido nesta máquina |
| Instalador embarca a CLI quando o binário existe (`!if /FileExists`) e a remove no uninstall | `tests/test_installer.py` |
| GUI continua sem console; CLI tem binário próprio | `test_gui_spec_stays_windowed` |

Detalhe de ambiente: one-file extrai para `%TEMP%`; aqui o `%TEMP%` do usuário é
bloqueado, então o teste rodou com `TEMP=.tmpdir\exe-tmp`. Numa máquina normal
não é preciso.

## F8 — binário revalidado com o ciclo C (2026-11-30)

| Checagem | Resultado |
|---|---|
| módulos `ai_bridge.*` no PYZ | **37** (eram 30) — inclui `context_exchange`, `review`, `consensus`, `workflow`, `workspaces`, `mcp_server` |
| `ai_bridge.cli` no PYZ | **ausente por decisão** (ver abaixo) |
| artefato | 35,2 MB · SHA-256 `5A23AF27…597F` |

### Experimento que falhou (e o que ele ensinou)

Tentei dar CLI ao `.exe` (despacho em `entry.py` + hiddenimport). Em fonte
funcionou (`python entry.py doctor --json` → exit 0). No **binário** travou:
`AI-Bridge.exe doctor --json` ficou >5 min com `exit=-1` e **0 bytes** em
stdout/stderr — `console=False` significa que o processo GUI não tem `stdout`
confiável.

Revertido: `entry.py` sem despacho, spec sem `ai_bridge.cli`, e três testes
travam a decisão (entry sem CLI, spec com `console=False`, RELEASE documentando).
A CLI continua no pacote pip, onde stdout existe.

## Ciclo C/F6 — fatia 4: workspaces autorizados (2026-11-30)

| Entrega | Evidência |
|---|---|
| `ai_bridge.workspaces/v1`: cadastro validado (existe, é diretório, resolvido, duplicata por caminho real, limite 20) | `tests/test_workspaces.py` (24) |
| Estado git **somente leitura**: branch, sha, dirty, nº de mudanças, worktrees | `test_git_state_reports_dirty_changes` |
| `is_repo_root` e `repo_root` explícitos — subpasta dentro de repo não é raiz de projeto | `test_subdirectory_inside_a_repo_is_flagged_as_not_the_root` |
| Entrada cujo diretório desapareceu vira `exists: false` (não é apagada sozinha) | `test_missing_directory_is_marked_not_dropped` |
| Cadastro gravado com modo 0600 e JSON versionado | `test_file_is_private_and_valid_json` |
| CLI `workspaces list/add/remove` | `tests/test_cli.py` (+4) |
| Seletor na UI: `datalist` alimentado por `get_workspaces` + botão "Autorizar este caminho" | `tests/test_ui_jobs.py` (+4) e DOM real |

DOM real: 2 opções carregadas no `datalist`, `list="workspaces"` nos dois campos
(Tarefas e Revisões), e salvar chamou `add_workspace` com o caminho digitado.

## Ciclo C/F6 — fatia 3: painel MCP (2026-11-30)

| Entrega | Evidência |
|---|---|
| `mcp_server.TOOLS` como fonte única + `catalog()` (transporte, comando, SDK, execução, ferramentas) | `tests/test_bridge_jobs.py` (+4) |
| Contrato: a lista da UI é a mesma que o servidor registra (regex nos decorators) | `test_mcp_tool_catalog_matches_the_registered_tools` |
| `sdk_status()` sem importar o pacote (`find_spec` + metadata) | `test_mcp_status_reports_sdk_availability` |
| Painel MCP: status, comando, cartões por ferramenta com selo leitura/mutação, dica de instalação quando falta o SDK | `tests/test_ui_jobs.py` (+5) e DOM real |
| Texto explícito: **não** executa MCPs externos automaticamente | `test_mcp_screen_says_external_servers_are_not_started` |

DOM real (760×1000): `Servidor pronto · transporte stdio · SDK 2.3.0`,
`comando: ai-bridge mcp serve`, 2 cartões de exemplo com selos `leitura` e
`mutação`, ponto de navegação verde, sem overflow.

## Ciclo C/F6 — fatia 2: tela Workflows (2026-11-30)

| Entrega | Evidência |
|---|---|
| Tela **Workflows**: especificação JSON, validação e plano em ondas | `tests/test_ui_jobs.py` (+5) e DOM real |
| Backend `plan_workflow` já existente; a tela só exibe (`markdown`) | `api('plan_workflow'` |
| Sem entrada não chama a API (0 chamadas) e mostra erro | DOM real: `calls: 0` |
| Aviso de que a entrada é **dados**: `command`/`shell`/`eval` recusados | texto na tela + teste do backend |
| Estado honesto: toda tarefa `pending`, nada de progresso fingido | `Toda tarefa começa em pending` |

### Bug meu, corrigido antes de commitar

O primeiro replace do menu criou **`btn-reviews` duplicado** (novo grupo +
grupo antigo "oculto"). Id repetido quebraria o listener. Removi o grupo órfão e
acrescentei teste que exige id único para os cinco elementos da tela.

## Ciclo C/F6 — fatia 1: tela Revisões e backend (2026-11-30)

| Entrega | Evidência |
|---|---|
| `Bridge.analyze_review / synthesize_consensus / plan_workflow / export_handoff` | `tests/test_bridge_jobs.py` (+11) |
| Tela **Revisões**: workspace, JSON de findings, JSON de opiniões, resultado e aviso "a decisão final é humana" | `tests/test_ui_jobs.py` (+6) e DOM real |
| Relatório só por `textContent` (conteúdo de agente nunca vira HTML) | `test_reviews_output_never_uses_innerhtml` |
| Redaction no relatório de revisão antes de ir para tela/log/CI | `test_render_redacts_credentials_in_evidence` |
| Handoff exportado pela UI vai para `~/.ai-bridge/handoffs` com modo 0600 | `test_export_handoff_writes_a_restricted_file` |

DOM real (760×1000): estado inicial "Nada analisado ainda.", análise renderiza o
markdown do backend, consenso mostra `divergent` com a divergência, sem overflow
horizontal e com os três controles acessíveis.

## Ciclo C/F5 — fatia 4: workflow DAG declarativo (2026-11-30)

| Entrega | Evidência |
|---|---|
| `ai_bridge.workflow/v1`: tarefas com dependências, agente, papel, timeout, retries, idempotência | `tests/test_workflow.py` (39) |
| **Sem eval**: `command`, `shell`, `eval`, `run`, `script` (e qualquer chave extra) são recusados | `test_executable_keys_are_refused`, `test_unknown_spec_key_is_refused` |
| Ciclo detectado (direto, longo, auto-dependência) e limite de profundidade | `test_direct_cycle_is_detected`, `test_depth_limit_is_enforced` |
| Retry só com idempotência declarada | `test_retry_requires_idempotency` |
| Ondas paralelizáveis + ordem topológica | `test_mixed_graph_respects_dependencies` |
| Estados explícitos; falha **bloqueia** dependentes em vez de rodar sem entrada | `test_failure_blocks_dependents_instead_of_running_them` |
| Retry idempotente até o limite, depois falha | `test_idempotent_task_is_retried_until_the_limit` |
| Stop-gate: fim, limite de iteração ou decisão de consenso | `test_stop_gate_respects_the_iteration_limit` |
| CLI `workflow validate --markdown/--json` (exit 0/1/3) | `tests/test_cli.py` (+6) |

Demonstração real: DAG de 4 tarefas → 3 ondas (`plan` → `impl` → `review, docs`),
`executed: false`, `requires_human_approval: true`; workflow com `command` recusado
com exit 1.

## Ciclo C/F5 — fatia 3: consenso adversarial (2026-11-30)

| Entrega | Evidência |
|---|---|
| `ai_bridge.consensus/v1` com veredito, confiança, notas e findings por revisor | `tests/test_consensus.py` (36) |
| Revisor duplicado recusado; consenso exige ≥2 independentes | `test_duplicate_reviewer_is_refused`, `test_single_reviewer_is_insufficient` |
| Veredito dividido é `divergent` — maioria **não** aprova | `test_split_verdicts_are_divergent_not_approved` |
| Achado crítico reprova mesmo com aprovação unânime | `test_critical_finding_rejects_even_with_unanimous_approval` |
| Divergências nomeiam revisor e veredito; abstenção não gera divergência | testes dedicados |
| Sem auto-merge: `auto_merge=false`, `requires_human_approval=true`, validação recusa o contrário | `test_merge_is_never_allowed`, `test_validate_result_rejects_bad_payloads` |
| Findings de vários revisores mesclados e deduplicados com origem | `test_findings_from_all_reviewers_are_merged_with_origin` |
| CLI `consensus check` com exit 0 (aprovado) / 1 (reprovado) / 4 (divergente ou insuficiente) | `tests/test_cli.py` (+9) |

Demonstração real: dois revisores com vereditos opostos → `divergent`, exit **4**,
relatório com `### Divergências` e os achados agregados de ambos.

## Ciclo C/F5 — fatia 2: revisão estruturada (2026-11-30)

| Entrega | Evidência |
|---|---|
| `ai_bridge.review/v1` com severity/file/line/evidence/remediation/confidence | `tests/test_review.py` (52) |
| Sinônimos de gravidade e confiança normalizados (PT/EN, `P0`–`P3`, `80%`, `alta`) | testes parametrizados |
| Caminho de arquivo seguro: relativo, sem `..`, sem absoluto, separador normalizado | `test_unsafe_paths_are_rejected` |
| Dedup por impressão digital + similaridade textual com linhas vizinhas | `test_identical_findings_are_merged`, `test_near_duplicates_on_adjacent_lines_are_merged` |
| Verificação de linha **sem descartar**: `verified`, `line_out_of_range`, `missing_file`, `escapes_workspace`, `unreadable` | `test_line_beyond_the_file_is_flagged_not_dropped` |
| Relatório markdown com rótulos PT (Bloqueador/Obrigatório/Observação) e aviso de achados não verificados | `test_render_mentions_unverified_findings` |
| CLI `review check --workspace --fail-on --markdown` (exit 0/1/3) | `tests/test_cli.py` (+6) |

Demonstração real: 3 findings → 2 após dedup (confiança 0,9 preservada), linha 9999
marcada `line_out_of_range`, `--fail-on critical` sai com 1 e sem a flag sai com 0.

## Ciclo C/F5 — fatia 1: context exchange portátil (2026-11-30)

Primeira fatia do ciclo C, iniciada após autorização genérica do operador.

| Entrega | Evidência |
|---|---|
| `ai_bridge.handoff/v1`: objetivo, decisões, base SHA, arquivos autorizados, diff, testes, pendências, referências | `tests/test_context_exchange.py` (30) |
| Redaction de credenciais antes de serializar (chaves, Bearer, chave privada, `token=`, URL com credencial) + home → `~` | testes parametrizados por formato |
| Limite de tamanho com truncamento **explícito** do diff | `test_diff_is_truncated_with_an_explicit_flag` |
| Hash sha256 do JSON canônico; `validate` recusa conteúdo alterado ou com credencial | `test_tampering_is_detected`, `test_handoff_with_credential_is_refused_on_validate` |
| Consentimento de destino com allowlist; destino novo re-assina o hash | `test_destination_requires_consent`, `test_destination_must_be_in_the_allowlist` |
| CLI `handoff export` / `handoff validate` (exit 0/1/3) | `tests/test_cli.py` (+4) |

### Bug real pego pelo próprio teste

O padrão de redaction de URL com credencial usava quantificadores ilimitados
(`[a-z0-9+.\-]*`) sobre o texto inteiro: num blob de 256 KB o motor entrava em
**backtracking quadrático** e o teste travou (>4 min). Medido e corrigido com
quantificadores limitados (`{0,31}`, `{1,128}`): 262 KB passam em 0,36 s.

## Coerência documental (2026-11-29)

Três documentos descreviam um produto que não existe mais:

| Documento | O que estava errado | Correção |
|---|---|---|
| `ARCHITECTURE.md` | não citava nenhum módulo de F2–F4/UX1; dizia que `execution.enabled` é "sempre false" (virou política); listava o achado A1 como aberto (corrigido no ciclo A) | diagrama com `runtime`/`supervisor`/`adapters`/`agent_jobs`/`cli`/`mcp_server`; seção Tarefas com o caminho de execução; A1 marcado como corrigido |
| `README.en.md` | sem CLI, sem Tarefas, sem MCP, sem o gate de execução | comandos, política e "Execution is opt-in" |
| `ROADMAP.md` | não registrava a dívida do `routing.py` | tabela de dívida registrada |

**Lacuna encontrada na auditoria**: `routing.py` (política de fallback) **não é
importado por nenhum módulo** — verificado por busca. O *fallback opt-in* que o V4
cita na lista de preservação **não está integrado**; a seleção real é por prefixo
de modelo em `proxy._select_target`. Registrado como **FAIL** na matriz de
conformidade, não como funcionalidade.

Testes de contrato novos travam: `ARCHITECTURE.md` não pode voltar a mencionar
execução "sempre false" nem omitir os módulos; `README.en.md` precisa cobrir CLI,
MCP e o gate; a dívida do `routing.py` precisa estar escrita nos dois documentos.

## Gate de release endurecido (2026-11-29)

O workflow de publicação tinha dois furos e a checagem do wheel repetia o ponto
cego que deixou `ai_bridge.adapters` de fora:

| Antes | Depois |
|---|---|
| publicava sem rodar a suíte | `pytest tests/` roda **antes** do build |
| conferia UI e registry, não subpacotes | exige `adapters/execution.py`, `process_runner.py`, `runtime.py`, `supervisor.py`, `execution_policy.py` e falha se `adapters` não estiver na lista de subpacotes |
| nenhum smoke do artefato | instala o wheel num venv limpo e roda `ai-bridge doctor --json` |

10 testes de contrato (`tests/test_release_workflow.py`) travam: nome do arquivo
(o Trusted Publisher depende dele), environment `pypi`, `id-token: write`,
actions com SHA de 40 caracteres, suíte antes do build, checagem de subpacotes,
smoke de instalação e consistência com `docs/RELEASE.md`.

Também atualizado o corpo do PR #2 com escopo, evidências, riscos e checklist do
V4 — o PR estava descrevendo apenas o ciclo A.

## Oitava passada — instalação limpa do wheel (2026-11-29)

| # | Defeito | Sev. | Correção |
|---|---|---|---|
| 18 | `packages = ["ai_bridge"]` deixava `ai_bridge.adapters` fora do wheel: instalação limpa quebrava em `doctor`/`agents`/Tarefas/MCP | **alto** | descoberta automática `include = ["ai_bridge*"]` |

Verificação real: wheel instalado num venv limpo e **usado** de um diretório
neutro (`doctor --json` exit 0, `agents list`, `jobs prune`, import de todos os
módulos novos). CI ganhou o passo de instalar e rodar; `test_packaging.py`
bloqueia a volta da lista explícita.

## Revisão adversarial — sétima passada: Claude Desktop e DSH (2026-11-29)

| # | Defeito | Sev. | Correção |
|---|---|---|---|
| 17 | `config_id` lido do backup era interpolado em caminho: `../../x` ou absoluto permitia gravar/apagar fora da configLibrary | **alto** | validação `[A-Za-z0-9_-]{1,64}` no ponto único |

`dsh_import` verificado: somente leitura, `yaml.safe_load`, sem segredo. O fluxo
de backup do Claude Desktop (snapshot único, sem sobrescrever o original) está
correto e coberto por teste.

## Revisão adversarial — sexta passada: launchers e discovery (2026-11-29)

| # | Defeito | Sev. | Correção |
|---|---|---|---|
| 16 | `_launch_cli` citava o caminho e o `Popen` citava de novo: o Windows recebia `cmd /k \"...\"` e o terminal nunca abria | **alto** | caminho cru na lista; citação única |

Medido com `subprocess.list2cmdline` (antes/depois) e coberto por 6 testes.
`discovery.py` foi verificado e está correto; SSRF por `base_url` configurada
fica registrado como risco residual (bloquear faixa privada quebraria Ollama em LAN).

**Nota de processo**: ao criar `tests/test_launchers.py` eu sobrescrevi 7 testes
existentes (o tool indicou "Updated file"). Percebi pela queda na contagem da
suíte, restaurei do HEAD e acrescentei os novos — 13 testes no arquivo.

## Revisão adversarial — quinta passada: roteamento e Responses (2026-11-29)

| # | Defeito | Sev. | Correção |
|---|---|---|---|
| 13 | item `reasoning`/`item_reference` virava mensagem `user` vazia enviada ao provedor | médio | só `type == "message"` produz turno |
| 14 | provedores homônimos com destinos diferentes: o último vencia e o fallback podia ir ao host errado | **alto** | `RoutingError` explícito |
| 15 | `max_attempts: "muitas"` levantava `ValueError` | baixo | cai para 1 tentativa |

## Revisão adversarial — quarta passada: config e tradução (2026-11-29)

| # | Defeito | Sev. | Correção |
|---|---|---|---|
| 11 | `config.save()` gravava `client_secret` com o umask e temporário `.tmp-<pid>` previsível | **alto** | `mkstemp` + 0600 + replace atômico |
| 12 | tradução descartava `is_error`, imagens em `tool_result` e quebrava sem `tool_use_id` | médio | prefixo `Erro:`, marcador de omissão, nota textual |

## Revisão adversarial — terceira passada: credenciais e PKCE (2026-11-29)

| # | Defeito | Sev. | Correção |
|---|---|---|---|
| 9 | `_atomic_write` criava o arquivo de token com o umask (0644): legível por outros usuários locais na primeira gravação | **alto em POSIX multiusuário** | `os.open(0o600)` + `chmod`; aperta arquivo antigo |
| 10 | callback de OAuth bindava o host do `redirect_uri` sem checar | médio | só loopback, senão `ValueError` |

PKCE (S256, verifier 64 bytes), single-use do `state`, ausência de token em log e
atomicidade da escrita foram verificados e estão corretos.

## Revisão adversarial — segunda passada: proxy (2026-11-29)

Três defeitos no `proxy.py` (intocado desde o ciclo A), todos corrigidos:

| # | Defeito | Sev. | Correção |
|---|---|---|---|
| 6 | `POST` com `text/plain` aceito (`force=True`) + nenhum check de `Origin`: página web podia gastar a conta do usuário via `127.0.0.1` | **alto** | `Origin` recusado em POST salvo `AI_BRIDGE_ALLOWED_ORIGINS` |
| 7 | sem `MAX_CONTENT_LENGTH`: corpo ilimitado na memória | médio | 32 MiB + 413 no formato do protocolo |
| 8 | upstream 200 sem JSON → exceção (500 com stack) | médio | 502 explícito |

Verificado como correto: escuta só em loopback, sem vazamento de credencial em
métricas/erros, truncamento do corpo de erro em 800 chars, refresh de 401 sem
loop. Detalhes e riscos residuais em `REVIEW-2026-11-29.md`.

## Revisão adversarial (2026-11-29)

Cinco defeitos reais encontrados e corrigidos, todos com teste; detalhes em
`REVIEW-2026-11-29.md`.

| # | Defeito | Sev. | Correção |
|---|---|---|---|
| 1 | `heartbeat` nunca era chamado: job > 30 s seria marcado `interrupted` por outro worker com o resultado real perdido | **crítico** | thread de batimento por job |
| 2 | política cacheada só por caminho: revogar o arquivo não fazia efeito | alto | cache com `mtime_ns` + tamanho |
| 3 | prévia executava `--help` a cada clique (bloqueia a UI até 20 s) | médio | cache de capacidades 60 s + `force=False` |
| 4 | `commonpath` case-sensitive: `c:\work` rejeitado por política em `C:\Work` | médio | `os.path.normcase` |
| 5 | `jobs prune` reportava `remaining` com teto de 500 | baixo | `JobStore.count()` |

Também corrigido: `docs/AGENTS.md` afirmava que supervisor com lease, MCP e
prompt por `argv` seguiam pendentes — documentação contra o código.

## UX1 — ciclo de vida do app e lista que se atualiza sozinha (fatia 3)

| Entrega | Evidência |
|---|---|
| `Bridge.recover_jobs()` marca como `interrupted` jobs de um processo que morreu; chamado no `entry.py` antes de abrir a janela | `test_recover_jobs_marks_stale_running_as_interrupted`, `test_entry_recovers_jobs_before_showing_the_window` |
| `Bridge.quit()` para o supervisor (`runtime.shutdown()`) e nunca falha ao fechar | `test_quit_stops_the_supervisor`, `test_quit_survives_a_broken_supervisor` |
| Lista de Tarefas se atualiza a cada 2,5 s **enquanto houver tarefa ativa** e para sozinha | DOM real: polls em 899/3407/5915/8428 ms, badge `running → succeeded`, timer `null` no fim |
| Sair da tela encerra o timer | `test_navigation_away_stops_the_refresh` |

### Bug que o teste de DOM pegou (e o estático não)

A linha que limpa o timer foi inserida por engano dentro de `renderSidebar()` em vez
de `go()`. Como `renderSidebar` roda no `tickRefresh` a cada 3 s, o auto-refresh era
morto antes do segundo ciclo: 2 polls em 11 s e badge preso em `running`. O teste
estático passava porque só verificava que a string existia em algum lugar do arquivo.
Corrigido movendo a limpeza para `go()` e o teste passou a exigir a linha **dentro**
do corpo de `go()` e ausente em `renderSidebar`.

Lição registrada: asserção textual sobre `app.js` não valida posicionamento; só o
DOM com relógio real prova cadência.

## F3 — retenção, limpeza e backpressure (fechando o DoD)

O checklist do F3 pedia "retenção e limpeza" e "backpressure"; nenhum dos dois existia.

| Entrega | Evidência |
|---|---|
| `JobStore.prune(older_than_days, dry_run=)` remove **só** jobs terminais antigos; nunca `queued`/`running`/`cancel_requested` | `test_prune_removes_only_old_terminal_jobs`, `test_prune_never_touches_cancel_requested` |
| `JobStore.count_active()` para medir ocupação da fila | `test_count_active_counts_non_terminal_states` |
| Política `max_queue` (padrão 50, teto 1000) | `test_max_queue_defaults_and_clamps` |
| `runtime.submit` recusa com `fila cheia (N/M)` em vez de enfileirar sem limite | `test_submit_refuses_when_the_queue_is_full` |
| `ai-bridge jobs prune --older-than N [--dry-run] [--json]` | `test_jobs_prune_dry_run_then_real` |

Demonstração real: com 1 job de 40 dias, 1 recém-concluído, 1 `queued` e 1
`running`, o `prune --older-than 30` removeu **1** e manteve os outros três
(`remaining: 2` porque um dos quatro era o `running` já contado).

Erro meu no caminho: um `str.replace` inseriu o bloco do `prune` **dentro** do
laço de subcomandos e quebrou a indentação do `cli.py`; detectado por
`invalid-syntax` do ruff e corrigido reescrevendo o bloco.

## F8 — instalador verificável (sem NSIS instalado)

O `.nsi` existia desde o ciclo A e **nunca tinha sido validado**. Defeitos encontrados:

| Defeito | Correção |
|---|---|
| `APP_VERSION "latest"` fixa no script | `!ifndef APP_VERSION` + `!error`; versão vem de `ai_bridge/version.py` |
| instalação por usuário sem `SetShellVarContext current` | adicionado no install **e** no uninstall (senão os atalhos iriam para all-users) |
| sem metadados de versão no `.exe` | `VIProductVersion` + `VIAddVersionKey` (X.Y.Z.W derivado) |
| `OutFile` fixo | `!ifdef OUTFILE` para CI/override |

`scripts/build_installer.py` gera o instalador e falha com instrução acionável:

```
python scripts/build_installer.py
ERRO: makensis (NSIS 3) não encontrado.
Instale com: winget install NSIS.NSIS   (ou choco install nsis)
exit=4
```

Dry-run (sem NSIS) reporta versão e ferramenta: `versão: 1.0.0 (VIProductVersion 1.0.0.0) · makensis: AUSENTE`.
16 testes de contrato (`tests/test_installer.py`) cobrem script e build script, incluindo
os códigos de saída 3/4/5. `scripts/` passou a ser lintado no CI.

## Cobertura dos módulos novos (medida, não estimada)

| Módulo | Cobertura |
|---|---|
| `execution_policy.py` | **100%** (era 82% antes dos testes de erro) |
| `supervisor.py` | 94% |
| `runtime.py` | 93% |
| `agent_jobs.py` | 92% |
| `adapters/process_runner.py` | 90% |
| total do pacote | 75% (inclui módulos legados sem teste unitário) |

## F8/G7 — artefato empacotado verificado

| Checagem | Resultado |
|---|---|
| módulos novos no PYZ | `runtime`, `execution_policy`, `supervisor`, `adapters.*`, `agent_jobs`, `agent_registry` — todos presentes |
| `ai_bridge.cli` / `mcp_server` | ausentes por desenho (CLI roda do pacote; MCP é extra opcional) |
| `ai_bridge.agents` (runner legado) | **removido do bundle** após desacoplar `JobStore.create` de `COMMANDS` |
| dependências de terceiros novas | nenhuma (`pydantic`/`uvicorn`/`mcp`/`psutil` fora) |
| artefato | 29,7 MB · SHA-256 `C248E43B…D14A1` |

Achado do caminho: `JobStore.create` validava o agente contra o runner
experimental, o que arrastava `agents.py` para dentro do binário; agora valida
contra o registro (`SPECS`). `JobStore.run()` (caminho antigo, morto) foi
removido junto.

## Homologação ao vivo (autorizada pelo operador, 2026-11-29)

Primeira execução real de agente, em repo descartável, sob política (120 s /
20 kB / codex / expira no dia). Detalhe completo em `HOMOLOGATION.md`.

| Cenário | Resultado |
|---|---|
| pelo processo do app (CODEX_HOME padrão) | `failed` em 2,2 s — **Access denied** ao criar `~/.codex/tmp` |
| pelo app com CODEX_HOME no workspace | inicia, mas **401** (sessão OAuth vive em `~/.codex/auth.json`) |
| fora do confinamento (shell do host) | **PASSOU** — revisão real com P1 (SQL injection, calc.py:9) e P2 (conexão não fechada) |

Conclusão: mecanismo aprovado; execução **pelo app neste host** é
`BLOCKED_BY_EXTERNAL` por confinamento de escrita, não por defeito do produto.

Produto evoluiu com isso: falhas agora são classificadas
(`permission`/`unauthorized`/`tls`/`network`/`usage`/`cancel_unconfirmed`) e
persistidas como rótulo curto, nunca como saída do agente; a UI mostra
`falha: <kind> — <hint>`.

## Ciclo B/UX1 — tela Tarefas com prévia e gate (fatia 1)

| Entrega | Evidência |
|---|---|
| Tela **Tarefas**: fila real, badges por estado, contagem e cancelamento só em estados canceláveis | `tests/test_ui_jobs.py` (11) + DOM real |
| Formulário de delegação com **prévia**: agente, modo, workspace, prompt, timeout → argv/cwd/limites/avisos | DOM real: `argv: node codex.js exec -`, `prompt: enviado por stdin` |
| Botão **Executar permanentemente desabilitado** nesta versão, com o motivo visível | `test_preview_never_enables_execution`, `test_run_form_has_the_gate_visible` |
| `Bridge.preview_agent_run` usa `execution.prepare_request` + `plan_run` (sem consentir, sem executar) | `tests/test_bridge_jobs.py` (12) |
| `Bridge.submit_agent_run` recusa por política e por falta de aprovação | `test_submit_is_blocked_while_execution_is_disabled`, `test_submit_requires_explicit_approval_when_enabled` |
| `agent_jobs.default_db_path()` como fonte única (CLI, MCP e UI usavam três cópias) | refatoração + testes existentes |

Nada executa: a prévia monta o plano e a submissão devolve `blocked: true`.
Habilitar a execução continua sendo decisão explícita do operador.

## Ciclo B/F4 — MCP stdio (fatia 2)

| Entrega | Evidência |
|---|---|
| `ai_bridge/mcp_server.py` com SDK oficial **mcp 2.3.0** (`MCPServer`, stdio) | `tests/test_mcp_server.py` |
| 8 ferramentas `bridge_*`: health, list_agents, agent_capabilities, jobs_list, job_status, job_result, job_cancel, submit_job | `list_tools` no cliente real |
| **Interop com cliente do SDK** (`ClientSession` sobre `stdio_client`), não simulador | `test_mcp_stdio_interop` |
| stdout é só protocolo; log vai para stderr | `test_server_speaks_only_protocol_on_stdout` |
| `bridge_submit_job` **recusa** enquanto `EXECUTION_ENABLED=False`; autorização nunca vem do conteúdo do modelo | `submit_payload['blocked'] is True` |
| `mcp` como **extra opcional** (`pip install "dz23aibridge[mcp]"`); CI instala em um job para rodar a interop | `.github/workflows/ci.yml` |

Achados do caminho: o SDK 2.x renomeou `FastMCP` para `MCPServer` (a mensagem de
erro do próprio SDK indicou a migração) e o `InitializeResult` usa `server_info`
em snake_case — o teste passou a checar o nome do servidor, não o atributo.

## Ciclo B/F4 — CLI (fatia 1)

| Entrega | Evidência |
|---|---|
| `ai_bridge/cli.py` com `doctor`, `agents list`, `jobs list/status/result/cancel` | `tests/test_cli.py` (12) |
| Exit codes fixos: 0 ok · 1 erro · 2 uso · 3 não encontrado · 4 bloqueado | testados por subprocesso |
| Saída JSON estável (`ai_bridge.doctor/v1`, `ai_bridge.jobs/v1`) e texto legível | idem |
| UTF-8 forçado na saída (console Windows é cp1252 e corrompia o JSON) | `_force_utf8()` |
| Sem segredo na saída, mesmo com chaves no ambiente | `test_cli_output_carries_no_secret_material` |
| Sem subcomando continua abrindo o desktop | `ai-bridge = ai_bridge.cli:main` |

Descobertas corrigidas no caminho: mensagem de erro em inglês vazando do store
para a CLI, e a versão de uma CLI que só imprime mensagem ("was not found")
aparecia como se fosse versão na saída de texto.

## Ciclo B/F3 — supervisor durável (fatia 1)

| Entrega | Evidência |
|---|---|
| `agent_jobs`: `claim_next` atômico (`BEGIN IMMEDIATE`), `heartbeat`, `reclaim_expired`, `idempotency_key` única, coluna `lease_until` + migração | `tests/test_f1_hardening.py` + `tests/test_supervisor.py` |
| `ai_bridge/supervisor.py`: fila FIFO, worker em thread, lease/heartbeat, concorrência limitada, `drain`, `start/stop` | 17 testes |
| Cancelamento só vira `cancelled` após o runner **confirmar** término; `unknown` vira `failed` | `test_cancel_running_job_waits_for_confirmation`, `test_cancel_with_unknown_termination_is_not_reported_as_cancelled` |
| Worker morto detectado por lease vencido (não por PID) | `test_expired_lease_means_dead_worker_and_becomes_interrupted` |
| Job de sessão anterior (sem payload em memória) vira `failed`, sem fingir recuperação | `test_job_without_payload_after_restart_is_failed_not_guessed` |

Nada é persistido além de metadados: o payload (prompt/plano) fica só em memória,
por decisão explícita do contrato.

### F2 — fatia 3: contrato de execução

| Entrega | Evidência |
|---|---|
| `adapters/execution.py` — `RunRequest`/`Limits`/`RunPlan`, `ai_bridge.run/v1` | `tests/test_adapter_execution.py` (17) |
| argv derivado de flags observadas; `codex exec -` e `codex review -` (prompt por stdin) | `--help` real dos subcomandos |
| modos reportados no probe, derivados das flags | codex `{review: True, delegate: True}`, claude `{delegate: True}` |
| `EXECUTION_ENABLED = False`; todo payload com `executed: false` | teste dedicado |

Efeito de segurança: no Codex o prompt deixa de ir em `argv` (achado S5), porque
o `--help` oficial declara leitura por stdin com `-`.
### F2 — fatia 2: capacidades verificadas

| Entrega | Evidência |
|---|---|
| `ai_bridge/adapters/capabilities.py` — probe de `--help`, digest SHA-256, lista de flags proibidas | `tests/test_adapter_capabilities.py` (12) |
| `agent_registry.probe_capabilities(id)` + flags candidatas por agente | `tests/test_adapter_capabilities.py` + descoberta real |
| Botão **Verificar** em cada cartão (lê `--help` ao vivo, mostra ✓/✗ e bypass ignorado) | DOM real: `exec ✓ · review ✓ · … · bypass ignorado: …` |
| `bridge.probe_agent_capabilities` (fronteira UI↔serviço) | mesmo teste de UI |

Resultado real: codex e claude expõem 7 e 5 flags verificadas; as flags de
bypass que as CLIs oferecem ficam registradas e **nunca** são adotadas.
## Acessibilidade e documentação (rodada 5)

| Verificação | Resultado |
|---|---|
| Contraste em DOM real (13 elementos da tela Agentes) | **AA** — mínimo 5,02:1 (antes: `--faint` em 3,76:1) |
| Token `--faint` | `#6b7187` → `#80869c` (≥4,75 no pior fundo, ≥5,18 no painel), mesma matiz |
| Guarda de regressão | `tests/test_ui_tokens.py` (5 testes, sem navegador) |
| Lint | `ai_bridge/` + `tests/` com `E4,E7,E9,F`, sem mutação |
| Documentos | `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `README.en.md`, `LICENSE` + contrato em `tests/test_docs_contract.py` |

## Riscos e bloqueios

- **BLOCKED_BY_EXTERNAL**: E2E desktop real (`pywebview`/`pythonnet`).
- **BLOCKED_BY_EXTERNAL**: execução real de agente — nenhum CLI P0 nativo nesta máquina.
- **Ambiente**: escritas em `%TEMP%` travam este Python; testes usam
  `TEMP=.tmpdir/` (ignorado no git).
- Contraste medido em DOM real: 13 elementos da tela Agentes em WCAG AA (mínimo 5,02:1).
- Dívida de lint em `tests/`: **zerada**; CI agora lint a `ai_bridge/` e `tests/`.

## Próximo comando reproduzível

```powershell
cd ai-bridge-main
$env:TEMP=(Resolve-Path .tmpdir).Path; $env:TMP=$env:TEMP; $env:TMPDIR=$env:TEMP
.\.venv\Scripts\python.exe -m pytest tests -q
```

Próxima fase: **ciclo B/F2** — Adapter SDK com contratos P0 e estratégia segura
para wrappers do Windows. Aguarda seleção explícita do operador.


## Encerramento da fase final (2026-11-30)

Fase final concluída no que o ambiente permite. Estado no SHA `92839be`:

| Item | Resultado |
|---|---|
| Suíte | 999 passed, 2 skipped |
| CI | 8/8 jobs verdes |
| Defeitos corrigidos no total | 28 (5 altos) |
| Artefatos RC | wheel, sdist, portátil, SBOM, checksums |
| Instalador | bloqueado (sem `makensis`) |
| Publicação | bloqueada (autorização do proprietário; PyPI 404) |
| Homologação ao vivo | não executada (ACL do host) |

Decisão: **não abrir novas rodadas de auditoria**. As três pendências exigem
terceiros (ferramenta, autorização, ambiente) e foram reportadas ao proprietário
com o procedimento exato de cada uma.

## Auditoria de regressão de superfície: main -> HEAD (2026-11-30)

Comparação automática entre `origin/main` (`e5a76e0`) e `20d5e1b`, por extração do
nome de cada item público nos dois lados.

| Superfície | Antes | Hoje | Removidos | Novos |
|---|---|---|---|---|
| Métodos do `Bridge` (`js_api`) | 37 | 53 | **0** | 16 |
| Rotas do proxy | 7 | 7 | **0** | 0 |
| Subcomandos da CLI | 0 | 16 | **0** | 16 (CLI nasceu no ciclo C) |
| Telas da UI | 7 | 12 | **0** | 5 (Agentes, Tarefas, MCP, Revisões, Workflows) |
| Arquivos do repositório | — | — | **0** | 92 adicionados, 36 modificados |
| Testes | 305 | 1034 | **0** | 729 |

Nenhum item de superfície foi removido. O que mudou de comportamento foram
**correções**, todas com teste:

* JSON inválido: 404 "Model not found" -> 400 com a causa real;
* requisição sem `messages`: era repassada (200) -> 400 na borda;
* stream truncado: emitia `error` + `message_stop` -> só `error`;
* modo navegador esconde os botões de janela (só nesse modo) e a navegação rola em
  vez de cortar 44 px.

Duas decisões de forma, não de remoção:

* a CLI ganhou binário próprio (`ai-bridge-cli.exe`) porque o binário de janela não
  tem `stdout` confiável — medido, ver RELEASE.md. A CLI continua existindo, e
  instalada via pip o comando segue sendo `ai-bridge`;
* o app abre no navegador **quando** a janela nativa falha; o caminho da janela
  nativa continua sendo o primeiro tentado e não foi alterado.

## Consolidação da fase de produto (2026-11-30, HEAD `f956379`)

Estado verificado, sem pendência de código conhecida:

| Item | Evidência |
|---|---|
| Suíte | 1063 testes + 2 skips |
| CI | 8/8 jobs verdes (3 SOs × 2 versões) |
| Commits na branch | 122 sobre `main` |
| Produto | app abre pelo executável; UI com 12 telas sem erro de console |
| Provedores | criados em um clique a partir da sessão de CLI, com modelos reais |
| Diagnóstico | credencial, validade e URL do request na tela e na CLI |
| Proxy | 3 rotas validadas com socket real; truncamento não vira sucesso |
| Execução | política criável pela UI; fila, supervisor e classificação de falha |
| Artefatos | portátil, wheel, sdist, SBOM e checksums no HEAD |

Pendências que exigem o proprietário: instalador (makensis), publicação (autorização),
primeira chamada real ao provedor (cota) e homologação com agente real (ACL do host).

Método que produziu resultado: exercitar o artefato, o socket e a tela — não só a
suíte. 15 defeitos reais vieram daí; nenhum apareceu em teste verde.
