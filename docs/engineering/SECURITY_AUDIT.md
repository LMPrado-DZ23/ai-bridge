# SECURITY_AUDIT — F0/F1 e audit do runner experimental

## Verificação corrente — 2026-12-12 — código `8103bfd` (HEAD documental segue este baseline)

Esta seção é a fonte de verdade para o estado atual. As rodadas históricas abaixo
foram preservadas para rastreabilidade e não devem ser lidas como o estado vigente.

| Controle | Evidência corrente | Estado |
|---|---|---|
| Autenticação própria do proxy (R1) | `pytest tests/test_proxy_auth.py tests/test_proxy.py tests/test_proxy_hardening.py tests/test_proxy_streaming_contract.py -q --basetemp .codex-run/security-current-tests` → **85 passed** | **PASS no contrato HTTP** |
| Token por instalação, hash no cofre, revogação/rotação/expiração | `ai_bridge/proxy_auth.py`; testes de cofre, isolamento, escopo, replay e rate limit | **PASS no contrato** |
| Sem credencial / escopo insuficiente | testes HTTP → 401/403; `/health` permanece aberto | **PASS no contrato** |
| SAST/lint | `ruff check --select E4,E7,E9,F ai_bridge tests scripts entry.py` → **All checks passed** | **PASS** |
| Higiene arquitetural (G11) | `scripts/architecture_check.py --json` → 51 módulos, 114 arestas, zero ciclos, zero artefatos gerados rastreados | **PASS** |
| Homologação live por cliente | execução live segue desligada por política/conta externa; não foi simulada | **BLOCKED_BY_EXTERNAL / NOT_TESTED** |

O PASS de R1 acima é de contrato automatizado. Ele não substitui a homologação
live de Claude Desktop, Claude Code e Codex Desktop, que continua explicitamente
pendente na matriz de compatibilidade. Nenhuma credencial real foi registrada
nesta evidência.

EVIDENCE: `git rev-parse HEAD` → `8103bfd` (baseline de código auditado; commit documental posterior não altera código).
EVIDENCE: suíte focalizada de proxy → 85 aprovados, zero falhas.
EVIDENCE: `scripts/architecture_check.py --json` → `ok=true`, zero ciclos.
EVIDENCE: Ruff seletivo → `All checks passed`.

Escopo: gateway existente, credenciais, e os módulos experimentais
`ai_bridge/agents.py` / `ai_bridge/agent_jobs.py` presentes na branch
`feat/agent-orchestration`.

Classificação: **MITIGADO** · **ABERTO** · **BLOQUEADO** (depende de ambiente externo).

## Resumo

| ID | Severidade | Item | Estado |
|---|---|---|---|
| S1 | Alto | Saída de agente sem limite de bytes | ABERTO (inalcançável pela UI) |
| S2 | Alto | Timeout não garante morte da árvore de processos | ABERTO (inalcançável pela UI) |
| S3 | Alto | Sem allowlist de repositório; worktree ≠ sandbox | ABERTO (inalcançável pela UI) |
| S4 | Médio | Flags de CLI não validadas por versão | ABERTO |
| S5 | Médio | Prompt via argv (visível em lista de processos) | ABERTO (F2) |
| S6 | Baixo | Worktree não é limpo após execução | MITIGADO (`cleanup_worktree`) |
| S7 | Alto | Máquina de estados sem cancelamento/interrupção | MITIGADO |
| S8 | Médio | Job preso em `running` após crash (sem recuperação) | MITIGADO |
| S9 | Médio | Sem API de listagem de jobs | MITIGADO |
| S10 | Baixo | SQLite sem WAL/migrações/índices | MITIGADO |
| S11 | Médio | Wrappers `.cmd/.bat/.ps1` no Windows | MITIGADO (UX0 recusa) |
| A1 | Alto (P0 funcional) | Preflight recusa provedor OAuth/`env_key` | MITIGADO |
| A2 | Baixo | `compat.py` declara `responses` para Claude OAuth | MITIGADO |
| A3 | Baixo | `open_url` aceitava qualquer URL iniciada pelo prefixo | MITIGADO (guarda única) |
| CI-1 | Médio | CI rodava `ruff format` mutando a árvore e sem pyflakes | MITIGADO |
| XSS-1 | Alto | Saída de agente poderia virar markup na tela | MITIGADO (teste em DOM real) |

## Mitigação central do ciclo UX0

A UI **não** expõe execução de agente: `agent_registry` não tem caminho que rode
uma tarefa, `execution.enabled` é `False` em todo payload e `bridge.get_agents`
é a única superfície. Mesmo assim, os achados altos do runner foram corrigidos
(S1, S2, S3, S7) em vez de apenas escondidos: se a execução for habilitada em
UX1, ela já parte de um runner com limite de saída, morte de árvore confirmada,
allowlist de workspace e máquina de estados com cancelamento.

## Evidências por achado

### S1 — saída ilimitada
`ai_bridge/agents.py:43-45` usa `capture_output=True` sem `max_output_bytes`;
um agente verboso pode consumir memória do processo principal.

### S2 — descendentes sobrevivem ao timeout
`ai_bridge/agents.py:48-50` apenas reporta `status: timeout`. `subprocess.run(timeout=)`
encerra o filho direto, não a árvore. Em Windows não há Job Object.
`docs/AGENTS.md:14` admite; a UI não executa, logo não explorável hoje.

### S3 — worktree não é sandbox
`ai_bridge/agents.py:34`: `Path(repository).resolve(strict=True)` aceita qualquer
diretório; o worktree isola *edições*, não leitura/`network`. Sem allowlist de
workspace. `docs/AGENTS.md:12` declara a limitação.

### S4 / S5 / S6
Flags fixas em `agents.py` (`--sandbox workspace-write`) sem validação por
versão instalada; prompt posicionado em `argv` (`delegate`). Ambos exigem
validação de `--help` por versão, que pertence ao Adapter SDK (F2) — ficam
explicitamente abertos com essa justificativa.

S6 **mitigado**: `cleanup_worktree()` remove o worktree só quando não há
mudanças pendentes; com alterações devolve `ok=False` + lista de mudanças e
mantém o diretório (a menos de `force=True`). Recusa caminhos que não criou.

### CI-1 — CI mutava a árvore
`.github/workflows/ci.yml` rodava `ruff format ai_bridge/ tests/` (sem
`--check`), reformatando 41+ arquivos em cada execução, e checava apenas
`E4,E7,E9` — sem `F` (pyflakes). Corrigido: lint bloqueante
`--select E4,E7,E9,F` sem mutação, `ruff format --check` informativo
(`continue-on-error`), `permissions: contents: read` e actions fixadas por SHA.
Três achados reais de pyflakes foram removidos: `codex.py` (import `os`),
`oauth_login.py` (variável `provider`), `proxy.py` (variável `headers`).

### XSS-1 — saída de agente como markup
`renderAgents` interpola `path`, `version`, `reason` e `label`. Teste em DOM
real com payload `<img onerror>`, `<script>` e `<svg onload>`: 0 `img`, 0
`svg`, 0 `script` criados, `window.__xss` indefinido e nenhum diálogo. No
backend, o texto hostil é preservado como dado e `execution.enabled` continua
`False` (`test_hostile_version_text_is_kept_as_data_and_changes_nothing`).

### S7 — estados inalcançáveis
`ai_bridge/agent_jobs.py:7-10`:

```python
TRANSITIONS = {
    "queued": {"running", "cancelled"},
    "running": {"succeeded", "failed", "timed_out"},
}
```

De `running` não há transição para `cancelled`, `cancel_requested` ou
`interrupted`. Cancelar um job em execução é impossível por contrato; a
recuperação pós-crash (`interrupted`) também.

### S8 / S9 / S10
Sem varredura de workers mortos, sem `list()`/`latest()`, sem PRAGMA de WAL,
sem versionamento de schema (`agent_jobs.py:16-25`).

### S11 — wrappers Windows (MITIGADO)
`agent_registry._is_wrapper` recusa `.cmd/.bat/.ps1` e devolve
`state="wrapper_rejected"` com remediação. Verificado nesta máquina:
`codex.CMD` e `claude.CMD` (shims npm) são recusados — ver `COMPATIBILITY_MATRIX.md`.

### A1 — preflight recusa OAuth (P0 funcional)
`ai_bridge/bridge.py` (`_preflight_active_provider`) exige `provider['api_key']`,
mas provedor OAuth recebe `api_key: ''` por construção (`config.py:181-186`).
Reprodução (sandbox temporário, sem tocar na config do usuário):

```
provider salvo: {'name': 'Codex (OAuth)', 'auth': {'kind':'oauth','source':'codex'},
                 'protocol': 'responses', 'api_key': '', 'cookie': ''}
preflight -> {'ok': False, 'error': 'O provedor Codex (OAuth) não tem uma chave API salva.'}
```

Efeito: `activate_target(..., 'bridge')` — o caminho do botão "AI Bridge" — falha
para todo provedor OAuth e para provedor com chave só em variável de ambiente.
`test_provider` já sabe validar OAuth (`bridge.py`, ramo `oauth.is_oauth`), mas
nunca é alcançado por causa do guard.

Correção planejada (UX1, com teste de regressão): trocar o guard por
"possui credencial utilizável" (`oauth.status()` → `has_key`/`connected`/`has_cookie`)
e fazer `test_provider` ler `env_key` quando não houver chave no keyring.

### A2 — matriz de compatibilidade incoerente (MITIGADO)
`compat.py` declarava `'Claude (OAuth)': responses=True`, mas essa fonte usa
protocolo `anthropic` (`oauth.py`) e é encaminhada para `/messages`
(`proxy.py`, ramo de passthrough). Corrigido para `responses=False`,
`chat=False`, nota "Protocolo Anthropic Messages (/messages via passthrough),
não Responses", com teste dedicado em `tests/test_compat.py`.

### A3 — allowlist assimétrica de URLs (MITIGADO)
`open_url` aceitava qualquer string iniciada por `http://localhost`, e
`open_external` usava `startswith`, que aceita `https://github.com/org/repo-evil`.
Agora existe uma guarda única (`_is_allowed_browser_url`) que compara **esquema,
host e fronteira de path**, rejeita userinfo (`user:pass@`) e qualquer esquema
que não seja `http(s)`. `open_url` também passou a devolver `{'ok': ...}` em vez
de `None`. Coberto por `tests/test_url_guard.py` (23 casos parametrizados).

### Dependência e artefato (F0)

| Verificação | Comando | Resultado |
|---|---|---|
| Auditoria de dependências | consulta em lote ao OSV (`querybatch`) sobre os 69 pacotes do venv | **0 vulnerabilidades** após atualizar `pip 25.0.1 → 26.3`; antes eram 12, todas no próprio `pip` (ferramenta de build, não empacotada) |
| Build local (Windows x64) | `PyInstaller --clean build.spec` | **exit 0**, `dist/AI-Bridge.exe` 24,3 MB, SHA-256 `3176186C…FD25A770` |
| Conteúdo do bundle | `PYZ-00.toc` | 18 módulos `ai_bridge.*` presentes, incluindo `ai_bridge.agent_registry`; **`agents`/`agent_jobs` ausentes** (nada os importa em runtime) |

Consequência de segurança: o binário publicado **não contém** o runner de
agentes, então não existe caminho de execução no artefato distribuído.

## Não verificado

- Nenhum teste real contra provedores com credencial (sem autorização de custo).
- Nenhuma execução de agente real (gate do ciclo UX1).
- Wrappers `.ps1` não foram executados; a recusa é por decisão de projeto.

## Endurecimento do proxy (revisão de 2026-11-29)

| Controle | Onde | Efeito |
|---|---|---|
| `Host` deve ser loopback | `_is_loopback_host` | bloqueia DNS rebinding |
| `Origin` recusado em POST salvo allowlist | `_origin_allowed` + `AI_BRIDGE_ALLOWED_ORIGINS` | bloqueia CSRF por página web |
| corpo limitado a 32 MiB | `MAX_CONTENT_LENGTH` + handler 413 | evita consumo de memória |
| upstream 200 sem JSON → 502 | `_passthrough` | erro explícito, sem stack trace |
| escuta só em 127.0.0.1 | `app.run(host='127.0.0.1')` | sem exposição de rede |

## Credenciais (revisão de 2026-11-29)

| Controle | Onde | Efeito |
|---|---|---|
| arquivo de token com modo 0600 | `oauth._atomic_write` | ilegível por outros usuários locais (POSIX) |
| escrita atômica via temporário + `replace` | idem | sem arquivo truncado em queda |
| arquivo permissivo de versão anterior é apertado | idem | corrige instalações já existentes |
| callback de OAuth só em loopback | `oauth_login.LOOPBACK_HOSTS` | não expõe o receptor de código na rede |
| `state` single-use e com TTL | `complete()` / `_prune()` | sem replay de código |

## Configuração (revisão de 2026-11-29)

| Controle | Onde | Efeito |
|---|---|---|
| `config.json` com modo 0600 | `config.save` | `client_secret` não fica legível por outros usuários |
| temporário único via `mkstemp` | idem | não segue symlink plantado (`.tmp-<pid>` antigo) |
| `api_key` legada migrada para keyring e removida do arquivo | `_migrate_legacy_keys` | sem credencial em texto puro no disco |
| config corrompido preservado como `config.corrupt-<ts>.json` | `config.load` | diagnóstico sem perder dados |

## Rodada 10 — auditoria dos módulos do ciclo C (2026-11-30)

Revisão dirigida aos módulos que recebem entrada externa (UI, CLI, MCP, arquivos):

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C1 | `prepare_request` aceitava prompt de qualquer tamanho; no `claude` o prompt vai em `argv` (`-p`), então acima de ~32k o spawn estoura com `OSError 206` no Windows | alto | limite de **64 KiB** com mensagem clara, antes de montar o comando |
| C2 | `~/.ai-bridge` era criado com permissão padrão (0755) enquanto o arquivo é 0600 — os caminhos de projeto ficavam legíveis por outros usuários | médio | diretório criado e corrigido para **0700** |
| C3 | `bridge_jobs_list(limit=...)` fazia `int()` sem proteção: entrada não numérica levantava exceção dentro do servidor MCP | médio | devolve `{'ok': False, 'error': 'limite inválido'}` |

Verificado e **sem achado**: `probe_capabilities` valida `agent_id` contra a lista de
specs (não monta caminho com entrada); `context_exchange` só lê saída de `git`, nunca
arquivo arbitrário; `review` resolve caminho e recusa escapar do workspace (inclusive
symlink); `consensus` e `workflow` não tocam disco nem executam código.

Evidência: `pytest` 906 passed; prova direta do limite —
`prepare_request('codex', 'x'*65537)` → `prompt acima de 64 KiB`.

## Rodada 11 — injeção de metacaractere no terminal (2026-11-30)

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C4 | `Popen(["cmd.exe", "/k", executable])` cita pensando no `CreateProcess`, mas o `cmd.exe` **reanalisa** a linha com as próprias regras. Um caminho sem espaços e com `&` (ex.: usuário `a&b`, ou `%VAR%`) não era citado e o cmd executaria o resto como outro comando | médio | `_console_executable()` cita conforme as regras do cmd e devolve o caminho **sem espaços a mais**; o branch direto do `cmd` passou a usar a linha montada por nós |

O branch do Windows Terminal **continua** passando o caminho cru: ali quem monta a
linha é o `list2cmdline` do `Popen`, e pré-citar reintroduziria o bug de aspas
escapadas (`\"`) que impedia o terminal de abrir. Está comentado no código.

Cobertura: 6 casos parametrizados, varredura de **todos** os caracteres
imprimíveis garantindo que nenhum metacaractere fica sem aspas, e teste de aspas
internas duplicadas (`""`).

Varredura de padrões em todo o pacote: **0** ocorrências de `shell=True`,
`os.system`, `eval`, `exec`, `pickle` e `yaml.load`; os 6 `chmod` e os 4 usos de
`tempfile` foram conferidos um a um.

## Rodada 12 — superfície HTTP (2026-11-30)

O ponto que mais importava já estava correto: **o proxy não repassa cabeçalhos do
cliente**. Cada pedido leva apenas os cabeçalhos que montamos (`Content-Type`,
`User-Agent`, credencial do provedor), então não há injeção de cabeçalho, CRLF nem
sequestro de `Authorization`. O host de entrada é validado contra loopback (defesa
contra DNS rebinding) e POST com `Origin` de fora é recusado.

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C5 | `base_url` sem validação de esquema: `file://`, `ftp://` ou `javascript:` só falhavam na hora do pedido, com erro genérico, e `https://user:pass@host` carregava credencial na URL | médio | `oauth.safe_base_url()` aceita **http/https**, recusa credencial embutida e host vazio; erro tipado `DestinationError` |
| C6 | destino inválido caía em `except MissingCredentials` (não cobria) → **500 HTML** do Flask | baixo | `DestinationError` é tratado: **400 JSON** `invalid_request_error` |
| C7 | stream SSE sem teto de bytes: um upstream quebrado transmite sem parar e o `read` timeout não dispara enquanto chegam bytes | médio | teto de **64 MiB** por resposta, encerrando com evento de erro em vez de segurar thread/memória |

Evidência: `resolve({'base_url': 'file:///etc/passwd'})` → `DestinationError`;
POST com destino `file://` → **400** `invalid_request_error`; stream de 128 MiB
gera `event: error` com `limite de 64 MiB` e encerra.

**Nota histórica (pré-R1)**: este residual pertence ao estado anterior à
autenticação própria do proxy. No estado corrente, `proxy_auth.authenticate()`
exige token nas rotas protegidas; consulte a verificação corrente no topo.

## Rodada 13 — OAuth: renovação concorrente (2026-11-30)

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C8 | `_load_or_refresh` pegava o `_LOCK` para ler e gravar o cache, mas **renovava fora do lock**. Duas requisições simultâneas com token expirado chamavam o provedor duas vezes; com refresh token rotativo (é o caso do OAuth da Anthropic) a segunda usa um token já consumido e pode **derrubar a sessão do usuário** | **alto** | lock **por provedor** (`_PROVIDER_LOCKS`) + releitura do disco dentro da seção crítica: renovação *single-flight*. Provedores diferentes não se bloqueiam |

Prova por experimento (6 threads, token expirado):

| Cenário | Renovações |
|---|---|
| com lock por provedor | **1** |
| sem o lock (código anterior) | **6** |

O teste `test_concurrent_requests_refresh_only_once` falha se o lock for
neutralizado — verificado executando a variante sem lock.

Também testado: `force_refresh` (após 401) **renova de fato** e não serve cache;
token válido em cache **não** dispara rede.

Sem achado nesta rodada: escrita atômica dos tokens (0600 via `os.open`,
`tempfile.mkstemp` + `replace`), migração de chaves legadas e mensagens de erro
(nenhuma inclui o token; falha de refresh loga status + 200 caracteres do corpo).

## Rodada 14 — escrita em configuração de terceiros (2026-11-30)

Revisados os três módulos que **escrevem na configuração de outros programas**.

O que já estava certo (verificado, não presumido):

- `claude_desktop_gateway.configure` valida o id do entry com regex, guarda o
  **primeiro** snapshot da configuração original, recusa JSON inválido sem tocar
  no arquivo e grava por `temp` + `replace`.
- `codex._write_config` cria **backup com carimbo de tempo** de `config.toml` e do
  catálogo antes da primeira alteração, guarda os valores originais das chaves que
  troca, e **recusa** mexer num `[model_providers.ai_bridge]` que não criou.
- `_split_root` separa corretamente raiz e tabelas, então a remoção de chaves de
  raiz nunca atinge `[profiles.*]`.

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C9 | `_set_win_env`/`_del_win_env` mexiam em `HKEY_CURRENT_USER\\Environment` engolindo **toda** exceção e **nunca eram chamadas**: código morto que simulava uma integração inexistente e esconderia falha se fosse ligada | baixo (latente) | removidas |
| C10 | `_STATE_FILE` era gravado com `write_text` direto: crash no meio deixava o backup ilegível | médio | gravação **atômica** (`temp` + `replace`) |
| C11 | state ilegível (`json.loads` estourando) subia exceção no `disconnect` | médio | `_read_state()` trata corrompido como ausente e o caminho seguro é **não remover** o bloco que não podemos provar nosso |

Evidência: config com bloco nosso + state truncado → `disconnect()` **não altera
uma linha** do arquivo.

## Rodada 15 — ponte UI↔Python e tradução de protocolo (2026-11-30)

**Verificado com prova, não por leitura**: montei uma configuração com chave falsa
(`sk-probe-DEADBEEF…`), chamei todos os métodos que a tela usa (`state`,
`get_settings`, `get_agents`, `get_workspaces`, `get_mcp_status`) e procurei o valor
na serialização. **Nenhum devolve a chave.** O que a UI recebe é
`auth: {kind, has_key, env_key}`.

Isso agora é teste de regressão: se alguém devolver o provider cru para o JS, a
suíte quebra.

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C12 | requisição malformada (`messages: [{}]`) levantava `KeyError` na tradução → **500 HTML** | médio | tradução protegida → **400** `invalid_request_error` |
| C13 | destino respondendo **200 com HTML** (portal de captura, proxy corporativo) estourava no `resp.json()` → 500 | médio | **502** `destino respondeu 200 sem JSON` |

A rota `/v1/responses` já tratava `ValueError` da tradução para 400 — conferido e
mantido.

**Residual**: campos sem equivalente em OpenAI (`top_k`, blocos `thinking`) são
descartados na tradução para `chat/completions`; quando o destino fala Anthropic ou
Responses nativamente o pedido vai intacto, então a perda só ocorre no caminho
traduzido e está documentada na matriz de compatibilidade.

## Rodada 16 — supervisor e fila: estado que mente (2026-11-30)

Pergunta da rodada: o histórico pode afirmar algo que não aconteceu?

**Verificado correto (com leitura dirigida, não impressão):**

- `TRANSITIONS` proíbe `cancel_requested → succeeded`; o `_finish` confere o
  estado **antes** de escolher o destino, então um processo que termina depois do
  cancelamento é confirmado como cancelado (ou `failed` com
  `cancel_unconfirmed`), nunca como sucesso.
- `run_once` **não** finge recuperar job sem payload: marca `failed`.
- `_loop` captura exceção de `run_once` e guarda em `self._error`: a thread do
  supervisor não morre e não trava os jobs seguintes.
- Duas instâncias do app não se atropelam: `interrupt_stale` usa **900 s** e o
  heartbeat renova `updated_epoch` a cada 5 s, então job vivo em outra instância
  não é marcado como interrompido.
- `claim_next` usa `BEGIN IMMEDIATE`: dois workers não pegam o mesmo job.

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C14 | job marcado `failed` **sem motivo** em dois caminhos: reinício com payload perdido e exceção interna | baixo (confiança no histórico) | `failure_kind`/`failure_hint` gravados: `restarted` ("reenvie") e `internal_error` (mensagem limitada a 200 caracteres) |

Evidência: `test_job_claimed_without_payload_says_it_was_a_restart`,
`test_runner_exception_records_internal_error`,
`test_internal_error_hint_is_bounded`.

## Rodada 17 — descoberta, shims e gate: nenhum achado, garantias fixadas (2026-11-30)

Esta rodada **não encontrou defeito**. O que foi verificado:

| Superfície | Verificação | Resultado |
|---|---|---|
| Resolução de shim (`wrappers.py`) | shim é lido (limite 64 KB), nunca executado; destino existe, é único, e `_inside()` com `commonpath` sobre caminhos resolvidos recusa alvo fora do diretório do shim | correto — 18 testes já cobriam |
| Execução de `--version` | `subprocess.run(lista, shell=False)` com timeout e saída limitada; shim nunca vira comando | correto |
| `discovery.py` | não chama subprocesso nenhum | correto |
| `dsh_import.py` | só lê (`yaml.safe_load`), não escreve | correto |
| **Gate** com política apagada | cache aquecido com `enabled: true`, arquivo removido → `enabled=False` | **fail-closed**, sem fail-open |
| **Gate** com política reescrita | `enabled: true` → arquivo passa a `false` → desliga na chamada seguinte | correto |
| **Gate** com JSON corrompido | `enabled=False` | correto |

O gate é o controle que decide se um agente pode executar; os três cenários acima
agora são **testes de regressão** (`test_deleting_the_policy_disables_execution_despite_a_warm_cache`,
`test_rewriting_the_policy_disabled_turns_execution_off`,
`test_corrupt_policy_disables_execution`), para que uma futura otimização de cache
não abra o gate por acidente.

## Encerramento da auditoria (17 rodadas)

| # | Achado | Gravidade | Rodada |
|---|---|---|---|
| C1 | prompt sem limite estoura `argv` no Windows | alto | 10 |
| C8 | renovação OAuth concorrente pode derrubar a sessão | **alto** | 13 |
| C2 | `~/.ai-bridge` 0755 com arquivo 0600 | médio | 10 |
| C3 | `int(limit)` sem proteção no servidor MCP | médio | 10 |
| C4 | metacaractere não citado no `cmd /k` | médio | 11 |
| C5 | `base_url` sem validação de esquema | médio | 12 |
| C7 | stream SSE sem teto de bytes | médio | 12 |
| C10 | state do Codex gravado sem atomicidade | médio | 14 |
| C11 | state corrompido estourava no `disconnect` | médio | 14 |
| C12 | pedido malformado → 500 HTML | médio | 15 |
| C13 | destino 200 com HTML → 500 | médio | 15 |
| C6 | destino inválido devolvia 500 em vez de 400 | baixo | 12 |
| C9 | helpers de registro mortos e silenciosos | baixo | 14 |
| C14 | `failed` sem motivo no histórico | baixo | 16 |

**Nota histórica (pré-R1)**: este residual pertence ao estado anterior à ativação
do cofre de tokens. O mecanismo corrente usa token próprio, escopo, expiração,
revogação, rate limit e proteção contra replay; consulte a verificação corrente.

## Rodada 18 — invariantes de tradução: dois turnos silenciados (2026-11-30)

Em vez de casos isolados, escrevi **invariantes** sobre a tradução
Anthropic→OpenAI e deixei que falhassem. Falharam em dois pontos, ambos reais:

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C15 | turno `assistant` com apenas `thinking` / `redacted_thinking` / `server_tool_use` virava `{'role': 'assistant'}` **sem `content` e sem `tool_calls`**; provedores estritos recusam a requisição inteira | médio | turno sem nada a dizer **não é emitido** |
| C16 | turno `user` cujo conteúdo era só de blocos sem equivalente (`document`, desconhecido) **desaparecia** da requisição — perda silenciosa de fala do usuário | médio | vira texto explícito `[conteúdo sem equivalente omitido: document]` |

Prova antes/depois (4 turnos, sendo 2 problemáticos):

```
antes:  assistant(thinking)      -> {'role':'assistant'}          # inválido
        user(document)           -> (nenhuma mensagem)            # perdido
depois: 3 mensagens, a do documento substituída por texto explícito
```

Invariantes agora permanentes: `test_assistant_turn_never_becomes_an_empty_message`
(3 tipos de bloco) e `test_user_turn_is_never_dropped` (2 tipos), mais preservação
de `tool_use`/`tool_use_id` ponta a ponta e prefixo `Erro:` de `is_error`.

## Rodada 19 — invariantes em Responses API e handoff (2026-11-30)

Mesmo método da rodada anterior: invariantes que podem falhar.

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C17 | `from_chat_response` fixava `"status": "completed"` e **ignorava `finish_reason`**. Um destino que para por limite (`length`/`max_tokens`) era reportado ao cliente como resposta **completa** — truncamento disfarçado de sucesso | médio | `status` derivado do `finish_reason`; `incomplete_details = {reason: max_output_tokens}` quando cortado |

Prova:

```
finish_reason=length -> incomplete  | {'reason': 'max_output_tokens'}
finish_reason=stop   -> completed   | None
```

Invariantes agora permanentes (7 em `tests/test_responses_api_unit.py`):
ids de tool call sobrevivem à ida e volta, `output_text` casa com o item de
mensagem, upstream degenerado (`{}`, `choices: []`) não estoura, `usage` mapeado,
`function_call_output` continua ligado ao seu `call_id`, `instructions` vira
mensagem de sistema.

Handoff: round-trip preserva o digest, redaction é idempotente e o sinal de
truncamento do diff sobrevive à serialização.

## Rodada 20 — invariantes do stream SSE (2026-11-30)

Terceira rodada do método de invariantes. O alvo era o stream sintetizado.

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C18 | `as_sse` emitia **sempre** `event: response.completed`. Um stream cortado por limite fechava como `completed` — contradizendo o `status: incomplete` do próprio payload. Cliente SSE decide pelo **nome do evento**, então o C17 estava anulado no caminho de streaming | médio | evento final derivado do status: `response.incomplete` quando truncado |
| C19 | `response.created` carregava `output_text` com o **texto final completo**: o cliente recebia a resposta inteira antes de qualquer delta, e UIs que renderizam `output_text` mostrariam o texto duas vezes | baixo (protocolo) | `created` sai com `output: []` e `output_text: ""` |

Prova:

```
antes:   último evento: event: response.completed   (com status=incomplete no payload)
depois:  último evento: event: response.incomplete
         created: output_text = ""                  (sem vazar o texto)
```

6 invariantes permanentes: nome do evento final casa com o status, todo chunk tem
`event:`+`data:` e o `data` é JSON com o mesmo `type`, começa em `created`, termina
em evento terminal, `created` não vaza texto e os deltas referenciam o item que foi
anunciado.

## Rodada 21 — invariantes da resposta Anthropic (2026-11-30)

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C20 | `to_anthropic_response` convertia JSON inválido de `tool_calls` em `input: {}`. O caso real é stream cortado no meio dos argumentos (`finish_reason: length`): a ferramenta seria chamada **sem argumento nenhum**, em silêncio, e o usuário veria um resultado errado sem saber por quê | médio | preserva o texto bruto em `{' _unparsed_arguments': ...}` (sem o espaço): o erro aparece em vez de virar execução vazia |

Prova: `arguments='{"a": 1'` → `{' _unparsed_arguments': '{"a": 1'}` (com a chave sem espaço, óbvio).

**Verificado sem achado** (invariantes novos, todos passando de primeira):
`message_start`/`message_stop` nas pontas, todo `content_block_delta` referencia um
bloco aberto, cada bloco aberto é fechado, `message_delta` leva o `stop_reason`
mapeado (`length` → `max_tokens`), e **stream vazio ainda produz a sequência
terminal** (o cliente não fica pendurado).

Nota: 5 das 6 falhas iniciais foram **erro do meu próprio teste** (parser cortando
`data: ` no lugar errado) — corrigi o teste, não o código.

## Rodada 22 — invariantes de `/v1/chat/completions` (2026-11-30)

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C21 | cliente **OpenAI** apontando para provedor **Anthropic**: o proxy mandava POST para `{base}/chat/completions`, endpoint que a Anthropic **não tem**, e devolvia o 404 do destino — confuso para quem chamou | médio | **501** explícito: "fala Anthropic Messages; use /v1/messages" |
| C22 | stream repassado podia terminar **sem `data: [DONE]`** quando o destino não manda o terminador; cliente OpenAI fica esperando indefinidamente | médio | terminador garantido quando o destino não envia (sem duplicar quando envia) |

Evidência: destino Anthropic → `501` com a mensagem certa; stream sem `[DONE]` no
upstream → resposta termina em `data: [DONE]`.

## Rodada 23 — stream de `/v1/messages` interrompido (2026-11-30)

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C23 | o gerador do stream em `/v1/messages` capturava apenas `httpx.TimeoutException` e `httpx.ConnectError`. Qualquer outra falha (erro de protocolo, leitura, bug na tradução) **escapava do gerador**, cortando a resposta HTTP sem evento terminal. O cliente exibia a **resposta parcial como se fosse a final**, sem erro | **alto** (mentira silenciosa em produção) | `except Exception` no gerador emite `event: error` — falha vira sinal terminal |

Evidência: destino que envia um delta e então levanta `RemoteProtocolError` →
antes: exceção escapava e o corpo terminava em `message_start` + delta;
depois: corpo contém `event: error` e o cliente sabe que a resposta falhou.

Os outros dois streams do proxy (`chat_completions` e `_upstream_stream`) **já**
capturavam `Exception` — verificado, não presumido.

## Rodada 24 — contrato de streaming nas três rotas (2026-11-30)

Depois de três achados da mesma família (C17, C18, C23), parei de corrigir
instância e escrevi o **contrato**: *toda resposta SSE termina num sinal
terminal*. Um arquivo de teste percorre as três rotas.

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C24 | `/v1/responses` com `stream: true` e falha do destino devolvia **JSON** (`application/json`), não SSE. Cliente que só entende eventos não vê começo nem fim: fica pendurado ou descarta em silêncio | médio | `_sse_failure()` emite `event: error` + `event: response.failed` para quem pediu stream; JSON continua para quem não pediu |

Resultado do contrato em `tests/test_proxy_streaming_contract.py`:

| Rota | Destino cai no meio | Veredito |
|---|---|---|
| `/v1/messages` | `event: error` | **passa** |
| `/v1/chat/completions` | `data: [DONE]` | **passa** |
| `/v1/responses` (falha antes de começar) | `event: error` + `response.failed` | **passa** (era C24) |

Família completa agora coberta: C17 (status), C18 (nome do evento final), C23
(exceção que escapava), C24 (formato errado para quem pediu stream).

## Rodada 25 — integridade da configuração alheia (2026-11-30)

Cinco invariantes sobre o gateway do Claude Desktop. **Nenhum achado**: o módulo
já fazia o certo, e agora isso está travado contra regressão.

| Invariante | Estado |
|---|---|
| `configure` duas vezes é idempotente (mesmo `config_id`, sem entry duplicada, snapshot original intacto) | **passa** |
| Falha no meio (meta não grava) não deixa `appliedId` apontando para configuração ausente — o rollback restaura | **passa** |
| Entry de terceiro sobrevive a conectar **e** desconectar, byte a byte | **passa** |
| Nenhum arquivo `.tmp` fica para trás | **passa** |
| `claude_desktop_config.json` corrompido é preservado byte a byte e `configure` recusa | **passa** |

A ordem de escrita já era a correta (`entry` → `meta` → `app_config`) com rollback
no `except`, e o snapshot original é mantido na primeira conexão — era o
comportamento certo por construção, verificado agora por teste.

Nota de processo: uma das cinco falhou na primeira execução e era **erro do meu
teste** (criei `meta` apontando para um entry que eu não havia criado). Corrigi o
cenário, não o código.

## Rodada 26 — auditoria completa de streaming (fase final) (2026-11-30)

Escopo: Anthropic Messages, OpenAI Chat, Responses, SSE, tradução entre
protocolos, encerramento prematuro, ausência de terminal, erro após parcial,
cancelamento pelo cliente, desconexão do destino, liberação de recursos e redação
nos logs.

| # | Achado | Gravidade | Correção |
|---|---|---|---|
| C25 | `stream_to_anthropic` inicializava `finish_reason='stop'`. Um upstream que **fecha o stream sem `finish_reason` e sem `[DONE]`** era encerrado como `end_turn` — truncamento reportado como sucesso | **alto** | `finish_reason=None` + `saw_done`; sem nenhum dos dois, emite `event: error` em vez de inventar `end_turn` |
| C26 | caminho OpenAI (`/v1/chat/completions`) repassava deltas e acrescentava `[DONE]`: truncamento virava fim normal | **alto** | cada `data:` é lido; sem `finish_reason` e sem `[DONE]` do destino, um `data: {"error": …}` é emitido antes do `[DONE]` |
| C27 | texto de exceção ia para o log sem redação (`stream interrompido: ...`) | médio | `_redact_log()` usa a redaction do handoff; teste com token realista garante que não vaza |

### Matriz de verificação por protocolo/propriedade

| Propriedade | Anthropic (/v1/messages) | OpenAI Chat | Responses | Verificação |
|---|---|---|---|---|
| Evento terminal sempre presente | `message_stop` | `data: [DONE]` | `response.completed`/`incomplete`/`failed` | contrato em `test_proxy_streaming_contract.py` |
| Truncamento ≠ sucesso | **C25** (EOF sem sinal → `error`) | **C26** (idem, via `data: {"error"}`) | status derivado de `finish_reason` (C17) | testes dedicados |
| Erro após resposta parcial | `event: error` (C23) | `data: {"error"}` | `_sse_failure` (C24) | testes de stream quebrado |
| Cancelamento pelo cliente | gerador fechado → `with httpx.stream` sai e fecha a conexão | idem | n/a (resposta sintetizada) | `test_client_cancel_closes_the_upstream` |
| Desconexão do destino | exceção capturada → evento terminal | idem | `502`/`_sse_failure` | testes de falha de conexão |
| Liberação de recursos | `with` + `close()` no gerador | idem | n/a | teste de cancelamento |
| Redação nos logs | `_redact_log` | idem | idem | `test_logs_do_not_carry_credentials` |

**Conclusão do escopo**: nenhum stream incompleto é interpretado como sucesso nas
três rotas. Limite declarado: quando o cliente fala OpenAI **passthrough** (destino
também OpenAI), o proxy encaminha os eventos do destino; ele agora detecta a
ausência de `finish_reason`, mas não reescreve deltas já emitidos.
