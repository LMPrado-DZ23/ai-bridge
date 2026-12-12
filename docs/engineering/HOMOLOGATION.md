# HOMOLOGATION — primeira execução real de agente (2026-11-29)

> **Atualização corrente — 2026-12-12 — código `8103bfd` (este documento pode seguir em commit documental):** os fluxos offline de UI
> foram executados novamente. `agents_screen_e2e.py` terminou com exit 0, confirmou
> foco por teclado, `aria-busy=false`, 30 cartões e ausência de overflow; `ui_form_e2e.py`
> terminou com exit 0, descobriu 2 modelos, confirmou conexão e salvamento. Isso não
> altera o estado da homologação live de agentes: o gateway continua com execução
> desligada por política e nenhum agente foi declarado homologado sem execução real.

Objetivo: provar o caminho completo `política → plano → processo → job` com um
agente de verdade, em um repositório **descartável**, sob limites apertados.

## Parâmetros usados (conservadores)

| Item | Valor |
|---|---|
| agente | `codex` (único com versão, `review` e flags verificados) |
| workspace | `.tmpdir/sandbox/repo` — repo git descartável com bug plantado |
| timeout | 120 s |
| saída máx | 20 000 bytes |
| concorrência | 1 |
| política | `.tmpdir/sandbox/policy.json`, expirando no mesmo dia |
| repositório do projeto | intocado (nenhuma política em `~/.ai-bridge`) |

## Resultado 1 — pelo app (processo do AI Bridge): BLOQUEADO pelo ambiente

```
job 444adfa3… state=failed em 2,2 s
returncode=1  bytes=331  terminated=n/a
WARNING: failed to clean up stale arg0 temp dirs: Acesso negado. (os error 5)
WARNING: proceeding, even though we could not create PATH aliases: Acesso negado. (os error 5)
         at path "<user-profile>/.codex/tmp/arg0-windows/codex-…"
Error: failed to initialize in-process app-server client: Acesso negado. (os error 5)
```

Causa: o processo filho não pode criar `~/.codex/tmp` **neste ambiente** (a
mesma restrição de escrita que atinge `%TEMP%`/`%LOCALAPPDATA%` para este Python).

Teste com `CODEX_HOME` dentro do workspace (alternativa gravável):

```
provider: openai · sandbox: read-only · approval: never
ERROR: unexpected status 401 Unauthorized: Missing bearer or basic authentication
```

Ou seja: deslocar o home resolve a permissão e **perde a sessão OAuth**, que vive
em `~/.codex/auth.json`. Copiar credencial não é opção.

## Resultado 2 — fora do confinamento: FUNCIONOU

O mesmo comando, lançado pelo shell do host, produziu revisão real em 8,7 s:

```
OpenAI Codex v0.171.0 · workdir: …\.tmpdir\sandbox\repo · model: gpt-5.6-luna
[P1] Parameterize the user name in the SQL query — calc.py:9-9
     string concatenation lets the caller alter the WHERE clause ("' OR 1=1 --")
[P2] Close the SQLite connection after fetching results — calc.py:7-10
     each call opens a connection and never closes it
```

Os dois defeitos plantados foram encontrados com arquivo e linha. O mecanismo do
AI Bridge (política → plano → spawn sem shell → captura limitada → estado do
job) é o mesmo nos dois casos; o que muda é o confinamento do processo.

## O que o produto aprendeu com isso

Falhas agora são **classificadas** e persistidas como rótulo curto — nunca a
saída do agente:

| `failure_kind` | Quando |
|---|---|
| `permission` | "acesso negado", "os error 5", "permission denied" |
| `unauthorized` | 401, "missing bearer", "not logged in" |
| `tls` | certificado inválido / `UnknownIssuer` |
| `network` | conexão recusada, timeout, DNS |
| `usage` | argumento não reconhecido pela CLI instalada |
| `cancel_unconfirmed` | cancelamento pedido, término não confirmado |

A UI mostra `falha: <kind> — <hint>`, então o usuário sabe se precisa logar,
corrigir permissão ou se é rede.

## Conclusão honesta

- **Integração real: PASSOU** (execução, captura, estado, revisão útil).
- **Pelo app neste host: BLOCKED_BY_EXTERNAL** — confinamento de escrita em
  `~/.codex` do processo do harness, não do AI Bridge.
- **Em um host normal** (usuário com `~/.codex` gravável), o mesmo caminho deve
  concluir: é o cenário que falta validar fora desta máquina.

## Reproduzir

```powershell
$env:AI_BRIDGE_POLICY_FILE = (Resolve-Path .tmpdir\sandbox\policy.json).Path
.\.venv\Scripts\python.exe -c "from ai_bridge import runtime; print(runtime.execution_enabled())"
```

Depois, na tela **Tarefas**: prévia → marcar "Autorizo esta execução" → Executar.

## Auditoria de acessibilidade (2026-11-30)

Medida no app rodando (Chromium), nas 12 telas, não por inspeção de código.

| Verificação | Resultado |
|---|---|
| Contraste de texto (WCAG AA: 4,5:1 normal / 3:1 grande) | **0 violações** |
| Botões sem nome acessível | **0** |
| Campos sem rótulo | **0** |
| `id` duplicado | **0** |
| Alvo de clique < 24×24 px | **0** |
| Salto na ordem de títulos | **0** |
| Foco visível (outline ou box-shadow) | **15/15** focáveis |
| Landmarks (`main`, `nav`, `header`) + `lang="pt-BR"` | presentes |
| Regiões vivas (`aria-live`/`role=status`) | 15 |

**Defeito encontrado e corrigido**: `aria-current` era aplicado só em Agentes,
Tarefas, Workflows, Revisões e MCP. Em **Configurações, Monitoramento e Logs** o item
ativo não era anunciado (medido: `aria-current = 0` com a tela ativa). Agora uma
varredura marca o item ativo e limpa os demais — verificado tela a tela: cada uma
expõe exatamente 1 `aria-current`, com o rótulo correto.

Limite desta auditoria: heurística própria em Chromium, não axe-core nem leitor de
tela real. Contraste foi calculado sobre a cor computada herdada; gradientes e
imagens de fundo não entram na conta.

## Proxy ponta a ponta com upstream HTTP real (2026-11-30)

Harness local: servidor HTTP falso nas três APIs + `proxy.start()` de verdade
(werkzeug em loopback) + `requests` consumindo os streams. Sem mock de `requests`:
o socket é real dos dois lados.

| Caso | Rota | Resultado |
|---|---|---|
| Anthropic → OpenAI traduzido (stream) | `POST /v1/messages` | 200 · `message_stop` presente |
| Anthropic non-stream | `POST /v1/messages` | 200 · `content[0].text` correto |
| OpenAI passthrough (stream) | `POST /v1/chat/completions` | 200 · `data: [DONE]` |
| OpenAI non-stream | `POST /v1/chat/completions` | 200 · `choices[0].message.content` correto |
| Responses API traduzida (stream) | `POST /v1/responses` | 200 · `response.completed` |
| Anthropic passthrough (provider anthropic) | `POST /v1/messages` | 200 · SSE repassado sem retradução |
| **Upstream truncado** | `POST /v1/messages` | 200 · **`event: error`** e **sem `message_stop`** |

**Defeito encontrado e corrigido**: no truncamento o proxy emitia `event: error` e
depois `event: message_stop`. Como `message_stop` significa "mensagem completa" para
o cliente Anthropic, o corte podia ser lido como sucesso — a correção C25 existia,
mas enfraquecida. Agora `message_stop` só sai em stream íntegro. Dois testes de
regressão em `tests/test_translate.py` (`test_truncated_stream_does_not_end_with_message_stop`
e `test_complete_stream_always_ends_with_message_stop`).

Limite: o upstream é falso (sem TLS, sem rate-limit, sem erros reais do provedor);
isto valida o contrato do proxy, não a compatibilidade com cada provedor.

## Fallback entre provedores: as 4 regras do README (2026-11-30)

Três upstreams HTTP falsos em loopback (503, 400 e saudável) + proxy real com
`routing.allow_fallback = true`. Cada regra verificada pelo **número de tentativas**
observadas nos servidores, não só pelo status devolvido.

| Regra do README | Resultado | Evidência |
|---|---|---|
| Falha transitória (503) tenta o próximo | **confirmada** | 2 tentativas: 503 e depois 200 da reserva |
| Erro de pedido (400) **nunca** troca de destino | **confirmada** | 1 tentativa, HTTP 400 devolvido |
| Streaming **não** faz fallback | **confirmada** | 1 tentativa, erro sinalizado no corpo (`data: {"error"…}`) |
| Provedor escolhido é usado quando saudável | **confirmada** | 1 tentativa, resposta do próprio provedor |

O caso de streaming sinaliza o erro em formato OpenAI (`data: {"error": …}`), não
com `event: error` (que é do protocolo Anthropic) — comportamento correto, conferido
no corpo.

Limites: os dublês não reproduzem TLS, rate-limit real, `Retry-After` nem erros de
provedor específico; a ordem de candidatos foi exercitada com `priority` explícita.

## Matriz de erros do proxy (2026-11-30)

Requisições inválidas enviadas por HTTP real ao proxy em execução, verificando
status e se o corpo vaza traceback.

| Caso | HTTP | Corpo |
|---|---|---|
| JSON inválido | **400** | `invalid_request_error`: "corpo da requisição deve ser um objeto JSON" |
| Corpo vazio | **400** | idem |
| `messages` ausente | **400** | "messages é obrigatório" (OpenAI: `code: invalid_request`) |
| `input` ausente (`/v1/responses`) | **400** | "input é obrigatório" |
| `model` ausente ou desconhecido | 404 | "Model not found in AI Bridge: …" |
| Provedor Anthropic na rota OpenAI | 501 | "Este provedor fala Anthropic Messages; use /v1/messages." — **intencional**, é erro de configuração do cliente |
| `GET` em rota `POST` | 405 | página padrão do Flask |
| Rota inexistente | 404 | página padrão do Flask |
| Corpo > 32 MiB | 413 | "corpo acima de 33554432 bytes" |
| `Origin` estrangeira | 403 | "origem não autorizada" |

Nenhum caso devolveu 500 nem vazou traceback.

**Defeitos encontrados e corrigidos**: JSON inválido e corpo vazio caíam em `{}` e
devolviam **404 "Model not found in AI Bridge: "** (nome vazio) — mensagem enganosa,
que manda quem depura para o lado errado. E requisição **sem o campo `messages`** era
repassada ao provedor e voltava 200. Ambos agora são 400 com mensagem própria.

Decisão registrada: `messages: []` (lista vazia) **não** é barrada na borda — segue
para o provedor, que responde 400. Validar conteúdo aqui quebraria 14 testes que
usam lista vazia como atalho e não é o papel do proxy substituir a API do destino.

## APIs de orquestração exercitadas como a UI as chama (2026-11-30)

Requisições HTTP reais ao `POST /api/<método>` do modo navegador — o mesmo caminho
que os botões das telas Revisões, Workflows e Consenso percorrem.

| Método | Entrada | Resultado |
|---|---|---|
| `analyze_review` | 2 achados em `README.md`, um com linha 1 e outro com linha 99999 | `ok:true`, `total:2`, `unverified:1`, `by_line_status {verified:1, line_out_of_range:1}`, fingerprint por achado |
| `analyze_review` | achado **sem `evidence`** | `ok:false`, "finding sem evidência" — entrada inválida é recusada por inteiro |
| `plan_workflow` | DAG de 4 tarefas | `waves [['plan'],['impl'],['review','docs']]`, `max_concurrency:1`, `requires_human_approval:true`, `executed:false` |
| `synthesize_consensus` | 2 revisores (aprova + rejeita) | `decision:'divergent'`, `auto_merge:false`, `requires_human_approval:true`, divergência registrada |
| `get_workspaces` | — | `ok:true`, `count:0` (nenhum workspace autorizado nesta máquina) |

O que isso confirma do contrato: **achado com linha fora do arquivo não é
descartado** — é marcado `line_out_of_range` e continua no resultado, com o total
preservado. Já **entrada estruturalmente inválida** (sem `evidence`, sem `line`)
recusa o lote com mensagem explícita, em vez de analisar parcialmente e devolver um
resultado que pareceria completo.

Limite: os achados foram sintéticos, apontando para arquivos deste repositório;
nenhum agente real gerou as revisões (ver G11).

## Execução ponta a ponta: política criada pela UI (2026-11-30)

Antes, sair do estado "execução desligada" exigia escrever um JSON à mão em
`~/.ai-bridge/execution-policy.json`. Agora a tela Tarefas tem o card **Habilitar
execução**: escolhe agentes descobertos, diretório autorizado, validade e teto, com
a caixa "Autorizo criar esta política" obrigatória.

Fluxo exercitado pela interface, contra o backend real:

| Passo | Resultado |
|---|---|
| Card com política ausente | "política ausente: …\.tmpdir\policy-test.json" |
| Criar (codex, diretório do repo, 5 dias, 120 s) | "Execução habilitada até 2026-12-05" |
| `execution_policy_status` (API) | `enabled: true` |
| Prévia de execução | `execution_enabled: true`, `argv` com `node …codex.js exec -`, prompt por stdin |
| Autorizo esta execução + Executar | job `fbca0a27d2ee` enfileirado e executado |
| Resultado do job | `failed` · `permission` · "sem permissão de escrita no diretório do agente (ex.: ~/.codex)" |

A cadeia inteira funciona: política, gravação em disco (0600), gate, fila,
supervisor, execução do processo e **classificação da falha**. O job não concluiu
porque o processo deste agente não pode escrever em `~/.codex` (ACL do host) — e o
app reportou exatamente isso, em vez de fingir sucesso ou travar.

Limite: nenhuma execução **bem-sucedida** de agente real foi obtida neste host; o
bloqueio é o ambiente (G11), não o código.

## Jornada completa provedor -> proxy -> cliente (2026-11-30)

Provado com um provedor real na configuração e um upstream HTTP local:

1. config descartável (`AI_BRIDGE_CONFIG`) com provedor `demo` apontando para
   `http://127.0.0.1:39085/v1`, protocolo `chat`, credencial por `DEMO_KEY`;
2. app iniciado com essa config: a UI mostra **1 provedor, 1 modelo, proxy ativo**;
3. `POST /v1/chat/completions` modelo `demo/demo-model` -> **200** com
   `{"content":"demo-ok"}`, resposta produzida pelo upstream;
4. `POST /v1/messages` (mesmo modelo) -> **200** com `content[0].text = "demo-ok"`,
   `stop_reason: end_turn` — tradução Anthropic->OpenAI funcionando no fio.

Isso fecha o caminho que o usuário percorre de verdade: cadastrar provedor, o app
listar, e um cliente falar com o proxy. O único trecho não exercitado com provedor
real é a credencial do provedor real (chave/OAuth), porque as do operador não estão
mais no disco.

Novidade de suporte: `AI_BRIDGE_CONFIG=<arquivo>` escolhe um perfil de configuração
alternativo, sem tocar no `~/.ai-bridge/config.json` — usado neste teste e útil para
perfis separados.

## Varredura de UI tela por tela (2026-11-30)

Auditoria automatizada nas 9 telas de navegação + assistente de provedor, medindo:
controle desabilitado sem motivo, alvo de clique menor que 20x20, texto cortado sem
`text-overflow: ellipsis` e presença de caminho de volta.

| Verificação | Antes | Depois |
|---|---|---|
| Controle desabilitado sem explicação | 1 (`run-approve` na tela Tarefas) | **0** |
| Texto cortado sem ellipsis | 0 | 0 |
| Alvo de clique pequeno | 0 | 0 |
| Tela sem caminho de volta | 0 (marca já é botão de início) | 0 |
| Assistente de provedor | 25 opções, com "Voltar" | ok |

Correção: o checkbox "Autorizo esta execução" ficava desabilitado sem dizer por quê.
Agora tem `title` dinâmico ("Crie a política de execução para liberar" / "Marque para
liberar o botão Executar") e `aria-describedby` apontando para o texto do gate.

Método registrado porque o detector precisa ser honesto: truncamento com
`text-overflow: ellipsis` é intencional e não conta como defeito — na primeira
passagem ele gerou um falso positivo na tela de Agentes.

## Modos de falha do ambiente (2026-11-30)

| Cenário | Como foi provocado | Resultado |
|---|---|---|
| **Porta 38771 ocupada** | outro processo escutando em 38771 | app subiu; proxy foi para 56207; estado `proxy_running: true` |
| Porta ocupada, aviso ao usuário | idem, depois da correção | tela inicial mostra "O proxy está em 64935 porque a porta 38771 está ocupada. Aponte o cliente para a porta exibida ou libere a original." |
| **config.json corrompido** | arquivo truncado (`{ "providers": [ { "name": "quebrado",`) | app subiu com padrões (0 provedores), `ok: true`, e o arquivo foi preservado como `config.corrupt-<epoch>.json` |

Correção: até esta rodada a troca de porta era **silenciosa** — o cliente apontado
para 38771 simplesmente parava de responder. `state` passou a expor
`configured_port` e `port_fallback`, e a home mostra um `role="alert"` com a porta
efetiva e as duas saídas (apontar o cliente ou liberar a original).

## Provedor a partir do login que já existe (2026-11-30)

O caminho mais curto para o app funcionar sem chave de API: a máquina já tinha
sessões válidas de **codex** (expira 2026-12-09) e **claude**, detectadas em modo
leitura por `oauth.SOURCES[*].load()`.

| Passo | Resultado |
|---|---|
| `detected_sessions` | `codex` e `claude`, com `base_url`, protocolo e `has_refresh` — **sem expor token** |
| Home com 0 provedores | card "Usar um login que já existe" com um botão por sessão |
| Clicar em "Usar Claude Code (Anthropic)" | provedor `claude` criado (`https://api.anthropic.com/v1`, protocolo `anthropic`, `auth: oauth`) |
| Clicar em "Usar Codex / ChatGPT" | provedor `codex` criado (`https://chatgpt.com/backend-api/codex`, `responses`) |
| Descoberta de modelos | Claude: tenta `/models`; Codex: o backend do ChatGPT **não expõe** `/models` e a UI mostra a orientação (informar a lista em Editar ou usar o preset) |
| Provedor sem modelo | o card **permanece** na tela com a instrução, em vez de sumir |

Layout: o card entrou dentro do `.ab-page-head` na primeira tentativa e espremeu o
título e os KPIs; foi movido para fora, com largura total (`.ab-card--wide`).

Limite: nenhuma chamada real ao provedor foi feita com essas sessões (isso gastaria
a cota do operador); a prova é a criação do provedor e a resolução de credencial.

## Modelo herdado da CLI (2026-11-30)

Provedor criado a partir de sessão OAuth nascia **sem modelos** quando o backend não
expõe `/models` — inútil na prática. Em vez de inventar identificadores, o app lê o
modelo que a própria CLI do usuário já escolheu:

| Fonte | Onde lê | Nesta máquina |
|---|---|---|
| codex | `$CODEX_HOME/config.toml` (ou `~/.codex/config.toml`), chave `model` | **`gpt-5.6-luna`** |
| claude | `~/.claude/settings.json` → `model` ou `env.ANTHROPIC_MODEL` | não configurado |
| gemini | `~/.gemini/settings.json` → `model`/`selectedModel` | não configurado |

Verificado ao vivo: `create_provider_from_session('codex')` devolve
`models: 1`, `model_source: "cli-config"`, `hint: "usando o modelo da CLI:
gpt-5.6-luna"`; a home mostra **1 provedor · 1 modelo** e o card de sessões some
(provedor utilizável, sem pendência).

Limite: o modelo vem da configuração da CLI; se o usuário trocar de modelo na CLI, o
provedor não acompanha sozinho — é preciso editar ou usar Atualizar modelos.

### Modelos do Claude vindos do binário instalado

Para o Claude não há `model` no `settings.json` desta máquina, mas o próprio binário
do Claude Code conhece os IDs que aceita. O app lê o executável em blocos de 8 MB e
extrai IDs no formato real `claude-<família>-<major>[-<minor>][-<data>]`:

```
25 modelos encontrados: claude-sonnet-4-5, claude-sonnet-4-5-20250929,
claude-opus-4-20250514, claude-opus-4-1-20250805, claude-haiku-4-5, ...
```

Filtros aplicados: só as famílias `opus`/`sonnet`/`haiku` (o binário também contém
codinomes internos, que a API não aceita) e minor de um dígito (evita fragmentos
como `claude-sonnet-4-20`).

Verificado ao vivo: `create_provider_from_session('claude')` devolve `models: 25`,
`model_source: "cli-config"` e o provedor fica `anthropic` /
`https://api.anthropic.com/v1` com os 25 modelos.

Limite: a lista é o que a CLI instalada conhece; não consulta a API e não ordena por
preferência.

## Request ao Anthropic validado sem gastar cota (2026-11-30)

Upstream local que **valida cabeçalhos e corpo** e devolve resposta Anthropic.

| Verificação | Resultado |
|---|---|
| Cabeçalhos recebidos | `authorization: Bearer sk-ant-…`, `anthropic-version: 2023-06-01`, `anthropic-beta: oauth-2025-04-20`, `content-type: application/json` |
| Corpo enviado | `{"model":"claude-sonnet-4-5","max_tokens":32,"stream":true,"messages":[…]} — prefixo do provedor removido` |
| Non-stream | 200 com o texto do upstream |
| Stream | 200 com `message_stop` |
| Upstream 401 | 401 com o corpo de erro **íntegro** |

### Dois defeitos encontrados

1. **Sessão do Claude expirada.** O refresh devolveu `invalid_grant` e o app dizia
   "Sessão OAuth não encontrada" — mensagem que manda procurar no lugar errado. Agora
   `MissingCredentials.reason` separa `missing` de `expired`, com o texto "a sessão
   expirou e não foi possível renová-la" + a dica de login.
2. **Erro do upstream duplamente codificado**: o corpo do destino virava *string*
   dentro de `error.message`. Agora `_upstream_error_response` repassa o erro
   estruturado com o status original; texto cru só quando o destino não devolve JSON.

Limite: nenhuma chamada à API real do Anthropic foi feita (a sessão está expirada e a
cota é do operador); a validação é do **formato** do request.

## Caminho do Codex (ChatGPT backend) validado com upstream local (2026-11-30)

Provedor `codex` (protocolo `responses`) apontado para um upstream local e chamado
pelo proxy:

| Verificação | Resultado |
|---|---|
| Caminho chamado | `/backend-api/codex/responses` (o mesmo do CLI) |
| Cabeçalhos | `authorization: Bearer …`, `chatgpt-account-id`, `originator: codex_cli_rs` |
| Corpo (stream) | `{"model":"gpt-5.6-luna","input":"oi","stream":true,"store":false}` |
| Corpo (non-stream) | idem com `store:false` e sem `stream` |
| Streaming | 200 com `response.completed` |
| Non-stream | 200 com `output_text = codex-ok` |
| Catálogo | `GET /v1/models` devolve `{object, data:[{id, object, created, owned_by, display_name}]}` |

`store: false` é injetado para `auth.source == 'codex'` (ou base_url com
`chatgpt.com`) porque o backend recusa a requisição sem ele — confirmado no corpo
capturado pelo upstream.

### Limitações registradas

* O CLI do Codex **também** envia `session_id` e `OpenAI-Beta`
  (`responses_websockets=2026-02-06`, encontrados no binário). O app não envia nenhum
  dos dois. Não adicionei por adivinhação: sem uma chamada real ao backend não há
  como saber se são exigidos. Fica registrado como risco conhecido.
* A sessão do Claude nesta máquina está expirada (`invalid_grant`), então o caminho
  Anthropic foi validado só no formato (ver seção anterior).

## Catálogo real do Codex vindo do cache do CLI (2026-11-30)

O `~/.codex/models_cache.json` guarda o catálogo que o backend do ChatGPT oferece,
com `slug`, `display_name` e `supported_in_api`. O app passou a usá-lo para semear o
provedor criado a partir da sessão:

```
12 modelos: gpt-5.6-luna (o do config.toml, primeiro), gpt-6.2-sol, gpt-6.2-astra,
gpt-6.1-terra, gpt-reserve, gpt-6.1-sol, gpt-6-astra, gpt-6-sol, gpt-6-luna,
gpt-5.6-sol, gpt-5.6-terra, codex-auto-review
```

Regras: só entram itens com `supported_in_api != false` e com `slug`; o rótulo é o
`display_name` do CLI. O modelo do `config.toml` vai primeiro.

Verificado ao vivo: `create_provider_from_session('codex')` devolve `models: 12`,
`model_source: "cli-config"`, e a home mostra **1 provedor · 12 modelos**.

Teste: o caso de sessão passou a fixar o catálogo com `monkeypatch` — antes ele lia o
cache real da máquina e quebrava por ambiente, o mesmo tipo de dependência oculta que
a política de execução já tinha exposto.

## Diagnóstico visível na tela de Provedores (2026-11-30)

`Bridge.provider_diagnostics()` alimenta uma linha por provedor, sem chamar a API de
inferência. Verificado na UI com dois provedores OAuth:

```
codex   OAuth · codex ✓   https://chatgpt.com/backend-api/codex · 12 modelos
        credencial: válida · expira 2026-12-09 09:55 · POST …/codex/responses
claude  OAuth · claude ✓  https://api.anthropic.com/v1 · 1 modelo
        credencial: válida · expira 2026-12-01 00:28 · POST …/v1/messages
```

Antes disso o usuário só descobria que a credencial estava vencida ao ver o request
falhar. Agora a validade e a URL exata aparecem antes de qualquer tentativa.

Limite: o diagnóstico lê a sessão e a configuração; não valida o token contra a API
(para isso seria preciso uma chamada real).

## Destinos honestos na home (2026-11-30)

Dois problemas na tela inicial:

1. **`claude_code` tinha `installed: True` fixo** — afirmava instalação que podia não
   existir. Agora `_target_state('claude_code')` consulta a descoberta real da CLI.
2. **Lista fixa de destinos** — a home mostrava os três sempre. Agora só entra o
   destino instalado (ou já conectado); os ausentes viram uma linha de contexto
   ("N destino(s) não instalado(s)…"), e um card ausente fica desabilitado, sem
   prometer integração.

Verificado na UI: 3 cards visíveis (todos instalados nesta máquina), nota vazia porque
não falta nenhum, e o card só navega quando `installed || connected`.

## Textos de execução seguem a política real (2026-11-30)

Havia três textos fixos afirmando o contrário do estado real — a política nesta máquina
está **ativa** (válida até 2026-12-07, agentes codex e claude), mas a tela dizia
"execução desativada" em três lugares:

| Onde | Antes | Agora |
|---|---|---|
| Tela Agentes (rodapé) | "Execução de tarefas está desativada nesta versão…" | "Execução liberada pela política (válida até 2026-12-07) · agentes: codex, claude · 1 diretório(s) permitido(s) · teto de 300s" |
| Tarefas (subtítulo e gate) | "a execução está desligada nesta versão" | mesmo texto da política ao vivo |
| Cartão por agente | "execução desativada" (fixo) | "execução liberada" / "fora da política" / "execução desligada" |
| Cartão de política | "Habilitar execução" mesmo com política ativa | "Política ativa" + "o formulário abaixo cria uma nova e substitui a atual" |

O texto sai de `describePolicy(execution_policy_status())`, com cache de 15 s.

Efeito colateral pego pelo próprio teste: a interpolação por agente não estava escapada
(`test_every_agent_field_interpolation_is_escaped`). Passou a calcular `policyHint` antes
do template e renderizar com `escHtml`.

### KPI "Executáveis" deixou de ser constante (2026-11-30)

`counts.executable` era literalmente `0` no código, com o comentário "execution is gated
off in this version". Com a política podendo estar ativa, o KPI repetia a mentira já
corrigida nos textos.

Agora `Bridge._annotate_executable()` cruza três conjuntos: instalados × autorizados
pela política × com adaptador de execução. Resultado nesta máquina (política válida até
2026-12-07 com `codex` e `claude`):

```
encontrados 10 · executáveis 2 · executable_agents ['claude', 'codex']
por agente: codex True, claude True, copilot False, … kimi False
```

O cartão de cada agente passa a distinguir três motivos em vez de um: "execução
liberada", "fora da política" e "sem adaptador de execução" (aider, copilot, gemini,
opencode, qwen, kimi, mistral e rea-agents não têm adaptador).

Dois testes com contrato antigo precisaram acompanhar: `get_agents` agora devolve o
payload da descoberta **mais** as anotações de política, então a comparação de igualdade
exata virou comparação de núcleo (`ok`, `schema`, `counts`, `agents`).

## Log de eventos: falha de escrita deixa de ser silenciosa (2026-11-30)

Exercitando Workflows e Revisões pela UI (ambos funcionam com os exemplos que a própria
tela mostra: `objective` no workflow, `severity/file/line/evidence` na revisão), gerei
tráfego real no proxy com `POST /v1/messages` sem provedor — 404 esperado, e o Monitor
passou a mostrar **6 requisições, 6 erros, top provedor, 3.4 ms, eventos com horário**.

A tela de Logs, porém, continuava vazia. Causa: `eventlog.append` engole `OSError` de
propósito (log nunca pode derrubar uma requisição), então quando o diretório não é
gravável o usuário via "Nenhum evento persistido ainda" para sempre, sem pista.

Correção: `eventlog.last_error()/status()` guardam e expõem a falha; `get_logs` devolve
`writable` e `write_error`; a tela mostra um alerta com o motivo real. Verificado ao vivo
neste ambiente (que não pode gravar em `~/.ai-bridge`):

```
Não foi possível gravar os eventos: PermissionError: [WinError 5] Acesso negado:
'<user-profile>/.ai-bridge/logs'
```

Limite: no app do usuário o diretório é gravável, então o alerta não aparece — o valor
está no caso de disco cheio, antivírus ou permissão alterada.

## Rodada 41 — defeitos fechados, UI exercitada e portátil verificado (2026-11-30)

### Três defeitos reproduzidos e corrigidos

| Defeito | Reprodução | Correção |
|---|---|---|
| Callback OAuth fora de loopback no ramo `:0/` | `begin(provider, 'http://10.0.0.5:0/oauth/callback')` abria o servidor no host da URL | `_require_loopback()` usado nos dois caminhos, antes do bind; agora levanta `ValueError` |
| Cookie órfão no keyring | `remove_provider('meu')` apagava só `meu`, deixava `cookie::meu` | apaga chave e cookie; teste garante que outro provedor não é tocado |
| `config import --force` duplicando | dois registros `codex` no `config.json` | substitui no lugar, informa `replaced`, passa `base_url` por `oauth.safe_base_url` e **não** grava `api_key` vinda do arquivo |

### UI no modo navegador (pywebview não sobe neste host)

10 superfícies abertas por clique: visão geral, provedores, agentes, tarefas, revisões,
workflows, MCP, monitoramento, logs e configurações. **0 erros de console.**

Caminhos exercitados de verdade:

| Tela | Erro | Caminho feliz |
|---|---|---|
| Workflows | JSON inválido → `Erro: Expecting property name…` | DAG de 2 tarefas → `## Workflow — ok · tarefas: 2 · ondas: 2` |
| Revisões | texto inválido → `Erro: Expecting value…` | 1 finding → `## Revisão — 1 achado(s)` com verificação de linha |
| Agentes | — | 10 encontrados · 2 executáveis · 19 verificados |

**Defeito de UI achado e corrigido:** clicar numa tela durante o boot era desfeito pelo
`go('home')` do fim do `boot()`. Com boot artificialmente lento (refresh de 2,5 s), o
clique em Agentes aos 400 ms agora marca `_navDuringBoot` e a tela **permanece** em
Agentes ao fim do boot.

### Portátil extraído (não o código-fonte)

```text
doctor --json        -> exit 0
agents list --json   -> exit 0
jobs list --json     -> exit 0, {"count":0,"execution_enabled":true}
mcp serve            -> initialize respondido: {"name":"ai-bridge","version":"1.0.0"}
                        stdout só protocolo; stderr leva {"event":"mcp_stdio_start"}
```

### O que segue NOT_RUN ou BLOCKED_BY_EXTERNAL

| Item | Estado | Comando que faltou |
|---|---|---|
| Execução ao vivo de agente | BLOCKED_BY_EXTERNAL | `~/.codex` não gravável neste host |
| Instalador NSIS | BLOCKED_BY_EXTERNAL | `makensis` ausente |
| Publicação | BLOCKED_BY_EXTERNAL | autorização do proprietário |
| Janela nativa / bandeja | NOT_RUN | pywebview não inicia aqui |
| App desktop em Linux/macOS | NOT_RUN | CI roda pytest; o app não foi aberto |
| Chamada real de inferência | NOT_RUN | consome cota do proprietário |


## R5 — homologação medida (2026-12-01, host local)

Relatório bruto: `docs/engineering/homologation/2026-12-01.json`.
Comando: `ai-bridge homologate run --out docs/engineering/homologation/2026-12-01.json`.

O harness roda **tudo o que não custa** (descoberta, versão, hash do binário, `--help`,
viabilidade do plano) e tenta a submissão **sem aprovação** só para registrar o motivo do
bloqueio. Sem `--allow-cost`, nada é executado.

| Agente | Versão | Binário (sha256) | Plano | Execução | Estado |
|---|---|---|---|---|---|
| codex | codex-cli 0.172.0 | `c54db6755e71` | ok | aprovação humana explícita é obrigatória | **BLOCKED_BY_EXTERNAL** |
| claude | 2.1.332 (Claude Code) | `7999fba95dbf` | ok | aprovação humana explícita é obrigatória | **BLOCKED_BY_EXTERNAL** |
| cursor | None | `9244cdfcf1f4` | sem adaptador de execução implementado | agente não autorizado pela política: 'cursor' | **NOT_RUN** |
| copilot | GitHub Copilot CLI 1.0.1 | `d16682dd7dc7` | ok | agente não autorizado pela política: 'copilot' | **BLOCKED_BY_EXTERNAL** |
| gemini | 0.71.1 | `ed3d5b269ace` | sem adaptador de execução implementado | agente não autorizado pela política: 'gemini' | **NOT_RUN** |
| opencode | 1.19.6 | `b53b698473bf` | ok | agente não autorizado pela política: 'opencode' | **BLOCKED_BY_EXTERNAL** |
| aider | aider.EXE 0.86.2 | `4ba24f0de90c` | sem adaptador de execução implementado | agente não autorizado pela política: 'aider' | **NOT_RUN** |
| qwen | 0.29.1 | `a5c19d0c0346` | ok | agente não autorizado pela política: 'qwen' | **BLOCKED_BY_EXTERNAL** |
| rea-agents | 6.10.1 | `5b2639f2f141` | sem adaptador de execução implementado | agente não autorizado pela política: 'rea-agents' | **NOT_RUN** |
| mistral | vibe 3.1.5 | `e4f83cf5e9d5` | sem adaptador de execução implementado | agente não autorizado pela política: 'mistral' | **NOT_RUN** |
| kimi | 2.8.1 | `4cd4d361c3c1 (parcial)` | ok | agente não autorizado pela política: 'kimi' | **BLOCKED_BY_EXTERNAL** |

**Leitura honesta:** `testados=11`, `homologados=0`, `bloqueados=6`, `sem_adaptador=5`,
`nao_instalados=8`. Os seis bloqueados têm motivo nominal (`aprovação humana explícita é
obrigatória` ou `agente não autorizado pela política`) — política vigente autoriza apenas
`codex` e `claude`, e mesmo eles exigem aprovação por pedido.

Nenhum agente foi declarado homologado. Para fechar o R5 é preciso executar um job real
por agente em host com home gravável e, para inferência, com cota autorizada pelo
proprietário.
