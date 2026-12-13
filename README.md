# AI Bridge

> Proxy local para conectar Claude Code, Claude Desktop e Codex Desktop a provedores compatíveis por API key, variável de ambiente ou OAuth reaproveitado da CLI.

[![CI](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/ci.yml)
[![Build](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/build.yml/badge.svg)](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/build.yml)

<p align="center">
  <img src="docs/images/current-destinos-2026-12-12.png" alt="AI Bridge no ambiente do operador: 11 provedores, 139 modelos e Claude Code conectado" width="880" />
</p>

<sub>**PDF histórico para revisão:** [docs/AI-Bridge-README-2026-12-01.pdf](docs/AI-Bridge-README-2026-12-01.pdf)
(gerado em 2026-12-01; não representa o README corrente; use os arquivos Markdown desta branch).</sub>

<sub>A imagem de capa é a captura atual fornecida pelo operador em 2026-12-12; as demais
capturas históricas estão registradas em [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md). Os números
11/139 descrevem aquele ambiente, não um catálogo fixo do projeto. Isso não é homologação live
de provedor ou agente.</sub>

<details><summary>Captura histórica de referência</summary>
<img src="docs/images/01-home-destinos.png" alt="Captura histórica da tela Destinos, registrada no manifesto de screenshots" width="880" />
</details>

<details><summary>Janela nativa do candidato Windows</summary>
<img src="docs/images/native-window-2026-12-13.png" alt="AI Bridge executado como janela nativa Windows em perfil temporário" width="684" />
</details>

---

## O que é

Aplicativo desktop (Windows, macOS e Linux) que roda um proxy HTTP em `127.0.0.1` e fala
o protocolo de cada cliente:

```
Claude Code / Claude Desktop ──(Anthropic Messages)──┐
Codex Desktop ───────────────(OpenAI Responses)──────┤──►  AI Bridge  ──►  Provedor
Outros clientes ─────────────(OpenAI Chat)───────────┘    127.0.0.1
```

## Telas de hoje

### Destinos — só aparece o que existe na máquina

Na captura de capa: os três destinos instalados nesta máquina e o card **“Usar um login
que já existe”**, que cria um provedor sem pedir chave aproveitando a sessão que a CLI já
gravou. Destino não instalado não vira card — fica numa linha de contexto.

### Agentes — descoberta automática

<p align="center">
  <img src="docs/images/02-agentes.png" alt="Tela Agentes com descoberta de CLIs e estados separados de instalação, autenticação e execução" width="880" />
</p>

O total de agentes varia por máquina e por PATH. A varredura olha PATH, npm global,
pnpm, `Programs`, `WindowsApps`, `~/.local/bin`, cargo, bun, deno **e** `~/.<app>/bin`
(é onde o Kimi Code se instala). Nomes que são auxiliares de outro programa
(`codex-command-runner`, `vibe-app-server`) ou runtime de modelo (`ollama`, `lmstudio`)
não entram como agente.

### Provedores — diagnóstico antes de tentar

<p align="center">
  <img src="docs/images/05-provedores-diagnostico.png" alt="Provedores com credencial, validade e URL do request" width="880" />
</p>

Cada provedor mostra **credencial (válida/expirada/ausente)**, **validade** e a
**URL exata** do request — sem fazer chamada de inferência para isso.

### Tarefas — política real, não texto de versão

<p align="center">
  <img src="docs/images/03-tarefas-politica.png" alt="Tarefas com política ativa e prévia de execução" width="880" />
</p>

Executar exige um arquivo de política criado pelo humano (agentes, diretórios, tetos e
validade) **e** a caixa "Autorizo esta execução" por pedido. Com política válida, a tela
diz o que ela libera; sem política, diz o que falta.

### Monitoramento — tráfego real medido

<p align="center">
  <img src="docs/images/04-monitoramento.png" alt="Monitoramento com requisições, erros, top provedor e latência" width="880" />
</p>

Contadores, latência e eventos recentes **sem prompts, tokens ou credenciais**. Sem
requisição, latência e top provedor ficam em `—` com aviso — não em `0 ms`.

## Estado desta versão (2026-12-13, HEAD `46119d8` verificável por `git rev-parse HEAD`)
<!-- current-head: branch-tip; current-ci: workflow -->

Publicado e verificado são coisas diferentes, e vale não confundi-las:

| O quê | Estado |
|---|---|
| **Release `latest`** | build de **2026-11-06**, anterior a este ciclo; não é o candidato desta branch |
| **Esta branch** (`codex/bridge-goal-continuity-v4`) | branch de homologação publicada; PR [#3](https://github.com/LMPrado-DZ23/ai-bridge/pull/3) aberto, sem merge/tag/release na `main`; artefatos onedir/NSIS/portátil verificados; substitui o snapshot de 2026-11-30 |
| **PyPI** | não publicado (`dz23aibridge` responde 404) |
| **Instalador NSIS** | candidato local gerado, instalado/desinstalado em sandbox; assinatura, SmartScreen e matriz Win10/Win11 pendentes |

## Estado verificado

| Item | Valor medido |
|---|---|
| Testes | **1414 passed, 2 skipped, 0 failed** no SHA `46119d8`; os dois skips dependem de capacidades condicionais do host |
| CI | [push 49157717063](https://github.com/LMPrado-DZ23/ai-bridge/actions/runs/49157717063) e [PR 49157721953](https://github.com/LMPrado-DZ23/ai-bridge/actions/runs/49157721953), ambos `success` no HEAD |
| Commits nesta branch | branch dedicada de homologação; HEAD verificável com `git rev-parse HEAD` |
<!-- current-head: branch-tip; current-ci: workflow -->
| Agentes | descoberta por máquina; não é uma lista fixa |
| Modelos por sessão | descoberta por provedor/CLI; os números da captura do operador (139) são daquele ambiente, não um catálogo fixo |
| Execução | política fail-closed; a execução live não foi homologada neste ambiente |
| Artefatos | `AI-Bridge.exe`, `ai-bridge-cli.exe`, portátil, wheel, sdist, SBOM, checksums |

Agentes encontrados nesta máquina:

| Agente | Versão | Caminho |
|---|---|---|
| Codex CLI | 0.172.0 | `%APPDATA%\npm\codex.CMD` |
| Claude Code | 2.1.332 | `%APPDATA%\npm\claude.CMD` |
| GitHub Copilot CLI | 1.0.117 | `Programs\Microsoft VS Code\bin\copilot-shim` |
| Gemini CLI | 0.71.1 | `%APPDATA%\npm\gemini.CMD` |
| OpenCode | 1.19.6 | `%APPDATA%\npm\opencode.CMD` |
| Aider | 0.86.2 | `~\.local\bin\aider.EXE` |
| Qwen Code | 0.29.1 | `%APPDATA%\npm\qwen.CMD` |
| REA Agents | 6.10.1 | `%APPDATA%\npm\rea-agents.CMD` |
| Mistral Vibe | 3.1.5 | `Python312\Scripts\vibe.EXE` |
| Kimi CLI | 2.8.1 | `~\.kimi-code\bin\kimi.exe` |

## Recursos

- **Provedor em um clique, sem chave**: se você já entrou com `codex` ou `claude`, a tela
  inicial oferece "usar um login que já existe". O provedor nasce com os modelos que a
  própria CLI conhece — 12 do Codex (do `models_cache.json`, com nome de exibição) e 25 do
  Claude (lidos do binário instalado) — e a credencial vem do seu login
- **Descoberta automática de agentes**: PATH + diretórios de instalação + `~/.<app>/bin`;
  catálogo curado só para nome e documentação, a tela mostra o que a varredura achar
- **Diagnóstico antes de tentar**: credencial, validade e URL do request por provedor, na
  tela e em `ai-bridge providers check`
- **Autenticação em três modos por provedor**
  - API key no keyring do sistema (nunca em arquivo)
  - variável de ambiente (`env_key`, estilo DeepSeek Harness)
  - **OAuth**: reutiliza a sessão de `codex`, `claude`, `gemini`, `gcloud`, `hf`,
    `wrangler` e `gh`, renova no mesmo endpoint da CLI e grava de volta; sem sessão, faz
    login PKCE com callback local
- **Descoberta automática de modelos** (`GET /models`, fallback `/api/tags` do Ollama) com
  filtro **só gratuitos**
- **Importação do DeepSeek Harness** (`~/.dsh/profiles/<perfil>/cordis.patch.yml`)
- **Catálogo unificado para o Codex Desktop**: um seletor só, misturando assinaturas OAuth
  e API keys, com conexão/desconexão reversível
- **Protocolos**: Anthropic Messages, OpenAI Chat Completions e OpenAI Responses, com
  *passthrough* de SSE sem retradução
- **Gate de execução auditável**: política criada pelo humano (`~/.ai-bridge/execution-policy.json`)
  mais autorização por pedido. Sem política, nada executa —
  ver [docs/engineering/EXECUTION_POLICY.md](docs/engineering/EXECUTION_POLICY.md)
- **Tela Tarefas**: fila persistente, estado por tarefa, cancelamento e **prévia de
  execução** (`argv`, diretório, limites, prompt por stdin). O texto de execução segue a
  política ao vivo; a tela de agentes distingue `execução liberada`, `fora da política` e
  `sem adaptador de execução`
- **Telas de orquestração**: **Revisões** (dedup e verificação de linha), **Workflows**
  (DAG em ondas, sem executar), **MCP** (ferramentas e estado do SDK) e **workspaces**
  autorizados
- **Contexto portátil e consenso**: `handoff` com redaction e hash; consenso com
  divergência registrada e **sem auto-merge**
- **Dois executáveis**: `AI-Bridge.exe` (janela) e `ai-bridge-cli.exe` (console), porque
  binário de janela não tem `stdout` confiável
- **Log de eventos com falha visível**: se o diretório de log não for gravável, a tela diz
  o motivo em vez de ficar vazia

## Download

**Download público atual — build antigo (`latest`, 2026-11-06):**

| Plataforma | Arquivo | Requisitos |
|---|---|---|
| **Windows 10/11 (x64) — instalador** | [AI-Bridge-Setup.exe](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest/download/AI-Bridge-Setup.exe) | instala por usuário, atalhos no Menu Iniciar, desinstalador e autostart opcional |
| **Windows 10/11 (x64) — portátil** | [AI-Bridge-Windows.exe](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest/download/AI-Bridge-Windows.exe) | executável portátil; usa o **WebView2** (já presente no Windows 10/11) |
| **Linux (x64)** | [AI-Bridge-Linux](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest/download/AI-Bridge-Linux) | build em Ubuntu 22.04; precisa de **GTK3 + WebKitGTK 4.1** (ex.: `libwebkit2gtk-4.1-0`) |
| **macOS (Apple Silicon)** | [AI-Bridge-macOS](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest/download/AI-Bridge-macOS) | build em `macos-latest` (arm64), **não assinado** |

> **Atenção ao que está publicado:** a release `latest` ainda aponta para um build anterior
> a este ciclo. A tabela acima é somente o download público; o que está descrito aqui é a branch
> `codex/professional-v2`, com
> artefatos gerados localmente em `release/` (hashes em
> [docs/RELEASE_CANDIDATE.md](docs/RELEASE_CANDIDATE.md)). PyPI segue sem publicação.

> Não são instaladores (`.msi`/`.dmg`/`.deb`) e sim **executáveis portáteis**: baixe,
> coloque em qualquer pasta e execute.

### Observações por sistema

- **Windows**: o `.exe` não é assinado, então o SmartScreen pode avisar
  ("Mais informações → Executar assim mesmo"). O ícone de bandeja funciona e a janela
  fecha de verdade ao clicar em X.
- **macOS (Apple Silicon)**: binário sem assinatura/notarização. Na primeira execução use
  **clique com botão direito → Abrir**, ou
  `xattr -d com.apple.quarantine AI-Bridge-macOS`. Em Macs **Intel**, compile do
  código-fonte.
- **Linux**: se o WebKitGTK 4.1 não estiver instalado:
  `sudo apt install libwebkit2gtk-4.1-0` (Ubuntu/Debian) ou o equivalente da sua distro.
- **Outras arquiteturas** (Windows ARM, Linux ARM): rode do código-fonte.

## Qual arquivo executar

| Arquivo | O que abre | Use quando |
|---|---|---|
| `AI-Bridge.exe` | **nada de console**; a interface abre no navegador (ou janela nativa, se o .NET permitir) | é este o aplicativo |
| `ai-bridge-cli.exe` | console | scripts, `doctor`, `providers check`, `mcp serve` |

Se aparecer uma janela de terminal preta ao abrir, o arquivo está errado: binário de
diagnóstico (`AI-Bridge-debug.exe`) não faz parte da entrega e é recusado pelo
empacotador. Rode `AI-Bridge.exe`.

Se o executável falhar antes de abrir, ele grava o traceback em
`~/.ai-bridge/crash.log` (ou em `AI_BRIDGE_CRASH_LOG`, se definido) — build de janela não
tem `stderr` para ler.

## Modo navegador (quando a janela nativa não abre)

`pywebview` precisa do runtime .NET que o `pythonnet` carrega. Em máquina onde ele falta,
o AI Bridge **não morre**: sobe a mesma UI por HTTP em `127.0.0.1` (porta efêmera, token
na URL, cabeçalho `X-Bridge-Token` na API) e abre o navegador.

```text
WARNING:ai_bridge:janela nativa indisponível (RuntimeError: Failed to resolve
Python.Runtime.Loader.Initialize); abrindo no navegador
AI Bridge rodando em http://127.0.0.1:60198/?t=...
```

Mesma interface, mesmos métodos do backend, mesma política: nada executa sem política e
aprovação. Diferença: os botões de janela viram no-op.

Para forçar esse modo:

```powershell
.\.venv\Scripts\python.exe entry.py --browser
```

## Rodar do código-fonte (qualquer SO com Python 3.10+)

```bash
git clone https://github.com/LMPrado-DZ23/ai-bridge.git
cd ai-bridge
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt     # Windows
# source .venv/bin/activate && pip install -r requirements.txt   # macOS/Linux
.venv\Scripts\python entry.py
```

Testes:

```bash
    python -m pytest tests -q     # a contagem varia com o ambiente; registre a saída real
```

## Fallback entre provedores (opt-in)

Por padrão o proxy tenta **um** provedor. Para permitir fallback em falha transitória
(5xx/429/timeout):

```json
{ "routing": { "allow_fallback": true, "max_attempts": 2 } }
```

Erro de autenticação/pedido (4xx) **nunca** troca de destino; streaming não faz fallback.

## Linha de comando

São **dois binários**: `AI-Bridge.exe` abre a janela (sem console) e
`ai-bridge-cli.exe` roda a CLI. Instalado pelo pip, o comando é `ai-bridge`. Tentar CLI
pelo binário de janela não funciona: sem console não há `stdout` confiável (medido:
`doctor --json` travou com **exit -1** e zero bytes).

```powershell
ai-bridge doctor                  # ambiente, versões e agentes descobertos
ai-bridge agents list --json      # descoberta (sem executar nada)
ai-bridge providers check         # credencial, validade e URL do request
ai-bridge providers check codex --json
ai-bridge config export --out backup.json   # provedores e preferências (sem chaves)
ai-bridge config import backup.json         # mescla, com backup do atual
ai-bridge jobs list --json        # fila persistente
ai-bridge jobs status <id>        # estado de um job
ai-bridge jobs result <id>        # resultado (a saída não é persistida por padrão)
ai-bridge jobs cancel <id>        # pede cancelamento
ai-bridge jobs prune --older-than 30 --dry-run
```

Exit codes: `0` sucesso · `1` erro · `2` uso inválido · `3` não encontrado ·
`4` bloqueado por política. A saída é sempre UTF-8 e nunca contém credenciais.

## Instalador (Windows)

```powershell
pip install -r requirements-build.txt
pyinstaller build.spec                 # dist/AI-Bridge.exe      (janela)
pyinstaller build_cli.spec             # dist/ai-bridge-cli.exe  (console)
python scripts/build_installer.py      # dist/AI-Bridge-Setup.exe
python scripts/build_release_candidate.py --out release   # portátil + SBOM + checksums
```

Requer **NSIS 3** (`winget install NSIS.NSIS`). Sem ele, o script termina com `exit 4` e a
instrução de instalação — nunca gera artefato pela metade. Instalação por usuário
(`%LOCALAPPDATA%\Programs`), atalhos, desinstalador e autostart **opt-in**; as configurações
em `~/.ai-bridge` são preservadas.

### Porta configurada ocupada

O AI Bridge usa `127.0.0.1:38771` por padrão. Se outro processo — por exemplo, um proxy do
DeepSeek Harness — já estiver escutando nessa porta, o aplicativo não encerra nem assume o
processo existente: ele sobe em uma porta livre e mostra um alerta com a porta efetiva.
Use essa porta nos clientes conectados enquanto o outro proxy estiver ativo, ou encerre o
processo concorrente pelo próprio aplicativo que o iniciou. Para diagnosticar no PowerShell:

```powershell
Get-NetTCPConnection -LocalPort 38771 -State Listen |
  Select-Object LocalPort,OwningProcess
Get-Process -Id <OwningProcess>
```

O rodapé e a tela inicial sempre exibem a porta efetiva. Não force `38771` nem altere o
processo concorrente; isso pode desconectar outro harness local.

## MCP (opcional)

```powershell
pip install "dz23aibridge[mcp]"
ai-bridge mcp serve          # stdout é exclusivamente protocolo
ai-bridge handoff export --objective "revisar X" --out h.json
ai-bridge review check findings.json --workspace . --fail-on high
ai-bridge consensus check opinions.json --markdown
ai-bridge workflow validate workflow.json --markdown
ai-bridge workspaces add . --label "Projeto"
```

Ferramentas (todas com prefixo `bridge_`): `bridge_health`, `bridge_list_agents`,
`bridge_agent_capabilities`, `bridge_jobs_list`, `bridge_job_status`,
`bridge_job_result`, `bridge_job_cancel` (mutação) e `bridge_submit_job` (mutação,
bloqueado sem política).

## Provedores suportados

**API key / variável de ambiente**: DeepSeek, OpenAI, Anthropic, Google Gemini, Groq,
Mistral, OpenRouter, Together, Ollama (local), Ollama Cloud, Xiaomi MiMo, Moonshot/Kimi,
Zhipu GLM, xAI Grok, LiteLLM Gateway e **qualquer endpoint OpenAI/Anthropic-compatible**.

**OAuth (reaproveita a CLI)**: Codex/ChatGPT, Claude Code, Gemini CLI, gcloud ADC,
Hugging Face, Cloudflare Wrangler e GitHub Copilot.

## Destinos suportados

| Destino | Protocolo | Como conecta |
|---|---|---|
| **Claude Code** | Anthropic | `ANTHROPIC_BASE_URL` + `ANTHROPIC_API_KEY` |
| **Claude Desktop** | gateway 3P | perfil reversível em `%LOCALAPPDATA%\Claude-3p\configLibrary` |
| **Codex Desktop** | OpenAI Responses | provider local + catálogo JSON unificado, alternável em um clique |

## Acesso ao proxy (R1)

O proxy exige credencial de cliente. Loopback **não** é autorização: qualquer processo
local — ou uma página no navegador, via DNS rebinding — alcança `127.0.0.1`.

Primeiro start cria um token `default` e grava o valor em `~/.ai-bridge/proxy-token.txt`
(0600). Para criar tokens por cliente:

```powershell
ai-bridge auth status                                  # tokens e exigência
ai-bridge auth create claude-code --scope inference    # mostra o segredo UMA vez
ai-bridge auth create codex --scope inference --days 30
ai-bridge auth revoke claude-code
ai-bridge auth rotate codex
```

O token entra no cliente como se fosse a chave dele — o proxy aceita os três formatos:

| Cliente | Como enviar |
|---|---|
| Claude Code | `ANTHROPIC_API_KEY=<token>` |
| Codex / clientes OpenAI | `OPENAI_API_KEY=<token>` (vai como `Authorization: Bearer`) |
| UI, MCP e integrações | cabeçalho `X-Bridge-Token: <token>` |

A tela **Configurações → Acesso ao proxy** lista, cria e revoga tokens; o segredo
aparece uma única vez e o disco guarda apenas `sha256(salt + token)`.

Rotas abertas: `/health` (sonda) e `/oauth/callback` (usa `state` de uso único).
Rate limit: 240 req/min por token (`AI_BRIDGE_RATE_LIMIT`), resposta 429 com
`Retry-After`. Decisão e alternativas descartadas em
[docs/engineering/ADR-0001-autenticacao-proxy.md](docs/engineering/ADR-0001-autenticacao-proxy.md).

## Resultados guardados (R2, opcional)

Persistir a saída de uma tarefa é **opt-in** e desligado por padrão:

```powershell
ai-bridge results enable --on                  # consentimento global
ai-bridge results status                       # modo, retenção, cota, itens
ai-bridge results list
ai-bridge results show <id>
ai-bridge results export <id> --out r.json
ai-bridge results delete <id> | --older-than 7 | --all
```

No app: **Tarefas → Resultados guardados**. Regras: redação de segredos antes de gravar,
AES-GCM em repouso com chave 0600 fora do banco, retenção em dias, cota total e por item
(cota cheia **recusa**, não descarta), exclusão individual ou em lote. Consulta também por
MCP (`bridge_results_list`, `bridge_result_get`, `bridge_result_delete`) e pelo escopo
`results:read`. Sem consentimento nada é gravado. ADR-0002.

A API autenticada expõe o que o escopo promete: `GET /v1/results` (lista, `?limit=N`) e
`GET /v1/results/<id>` (conteúdo decifrado com verificação de hash). Sem o escopo → 403;
com o armazenamento desligado → 409 `results_disabled`.

## Plugin do Claude Code (R3, opcional)

```powershell
ai-bridge plugin build --out .\plugin-ai-bridge      # gera e inspeciona
ai-bridge plugin install                              # ~/.claude/plugins/ai-bridge
ai-bridge plugin validate                             # usa o validador do próprio host
ai-bridge plugin uninstall
```

Onze comandos (`setup`, `doctor`, `status`, `result`, `cancel`, `delegate`, `review`,
`adversarial-review`, `consensus`, `rescue`, `transfer`) são **wrappers da CLI** — o plugin
não duplica orquestração e o host também alcança o MCP embutido. Hooks de `SessionStart`/
`Stop` só com `--hooks`; o review gate (`ai-bridge gate check`) exige limites de iteração,
tempo e orçamento e nunca falha a sessão do host. Estado: validação pelo host **PASS**;
execução de um comando dentro de sessão real **não executada**.

## Tipos de sessão (R2)

```powershell
ai-bridge sessions kinds              # nativa, supervisor, handoff, nova execução
ai-bridge sessions kinds --agent codex
```

O produto distingue os quatro caminhos e **nunca** apresenta reconstrução de contexto como
retomada nativa. Hoje `native_resume` é `false` para todos os agentes: nenhum declara
retomada oficial verificada neste host. Handoff e nova execução a partir de contexto são
comprovados; "retomar" a sessão interna do agente não é.

## Homologação (R5)

```powershell
ai-bridge homologate run --out relatorio.json
```

Mede tudo o que não custa (versão, SHA-256 do binário, `--help`, viabilidade do plano) e
registra separadamente instalação, plano, autorização e execução. Na medição offline deste
run: **17 CLIs instaladas sondadas, 8 bloqueadas pela política, 9 sem adaptador e 12 não
instaladas**; nenhum job live foi criado nesse lote. Nenhum agente é declarado homologado
sem tarefa real executada.

## Requisitos da janela nativa (R6)

A janela usa EdgeChromium via pywebview, que exige **pythonnet + runtime .NET** e o
**WebView2 Runtime**. Sem eles o app abre no modo navegador e o motivo fica visível:

```powershell
ai-bridge doctor        # campo "desktop": motivos e ações
```

```powershell
winget install Microsoft.DotNet.DesktopRuntime.8
winget install Microsoft.EdgeWebView2Runtime
```

Causa raiz medida e detalhada em `docs/engineering/TROUBLESHOOTING.md`. O smoke nativo
local atual passou lifecycle, geometria e tray; isso não substitui a matriz DPI externa.

## Checklist de release (R7)

```powershell
.\\.venv\\Scripts\\python.exe scripts\\release_check.py
```

Verifica branch, árvore limpa, tag no HEAD, hashes contra `SHA256SUMS.txt`, SBOM, **conteúdo
do wheel**, **execução do CLI dentro do zip portátil**, docs citando o build, CI do HEAD e
ausência de publicação desta sessão. Com `--with-tests` roda também a suíte e registra a
contagem real. Imprime
`pronto para publicar: não` enquanto houver `NOT_RUN`/`BLOCKED_BY_EXTERNAL`. Nada publica.

## Segurança

- Chaves nunca vão para `~/.ai-bridge/config.json`; ficam no keyring, em variável de
  ambiente ou no arquivo da própria CLI (OAuth).
- Proxy exclusivamente em `127.0.0.1`; em modo navegador, token por execução em
  `runtime.json` (0600) e cabeçalho `X-Bridge-Token`.
- A UI recebe apenas booleanos de estado (`has_key`, `connected`), nunca o segredo.
- Login OAuth restrito a loopback, `state` de uso único e servidor encerrado ao final.
- Log de requisição guarda método, caminho, status e duração — **nunca** prompt, token ou
  cookie.

## Limites conhecidos (o que ainda não foi provado)

| Limite | Situação |
|---|---|
| **Primeira chamada real ao provedor** | validei o *formato* do request (cabeçalhos e corpo conferidos por upstream local), mas nenhuma inferência real foi feita com sua sessão — isso consome cota do proprietário |
| **Execução de agente até o fim** | Codex concluiu uma tarefa controlada em workspace descartável; Claude foi bloqueado com `unauthorized` por sessão ausente/expirada. Continuidade Claude→Codex completa ainda não foi homologada |
| **Instalador NSIS** | `dist/AI-Bridge-Setup.exe` gerado com NSIS e smoke de instalação/desinstalação aprovado; assinatura e matriz Win10/Win11 pendentes |
| **Publicação** | PyPI não publicado; release `latest` aponta para build anterior |
| **Janela nativa** | smoke local aprovado (geometria, minimizar/restaurar, maximizar, resize e tray); DPI 100/125/150/200, SmartScreen, assinatura e máquina limpa externa pendentes |

## Documentação

- [docs/engineering/HOMOLOGATION.md](docs/engineering/HOMOLOGATION.md) — cada verificação
  feita, com resultado e limite do que ela prova
- [docs/OAUTH.md](docs/OAUTH.md) — fontes OAuth, refresh, PKCE e como criar um adaptador
- [docs/AUDITORIA.md](docs/AUDITORIA.md) — guia para auditoria independente
- [docs/engineering/EXECUTION_POLICY.md](docs/engineering/EXECUTION_POLICY.md) — política de execução
- [docs/engineering/COMPATIBILITY_MATRIX.md](docs/engineering/COMPATIBILITY_MATRIX.md) — matriz por agente
- [docs/RELEASE_CANDIDATE.md](docs/RELEASE_CANDIDATE.md) — artefatos e hashes
- [docs/PROGRESS.md](docs/PROGRESS.md) — ondas, evidências e critérios de aceite

## Estrutura

```
ai_bridge/
├── proxy.py          # rotas Anthropic/OpenAI e passthrough SSE
├── oauth.py          # fontes de credencial (codex, claude, gemini, gcloud, hf, cf, copilot)
├── cli_models.py     # modelos que a CLI já conhece (codex cache, binário do claude)
├── agent_registry.py # descoberta de CLIs (PATH + diretórios de instalação + ~/.<app>/bin)
├── execution_policy.py # política que libera execução (fail-closed)
├── agent_jobs.py     # fila SQLite (WAL, migrações, cancelamento)
├── bridge.py         # API JS↔Python da interface
├── config.py         # provedores, keyring, env_key
├── eventlog.py       # log de requisições com falha visível
└── ui/               # index.html, app.css, app.js
tests/                # suíte offline; a saída real é registrada por execução
docs/images/          # capturas reais versionadas; proveniência em SCREENSHOTS.md
```

## Licença

MIT
