# AI Bridge

> Proxy local que conecta Claude Code, Claude Desktop e Codex Desktop a **qualquer provedor de IA** — por API key, variável de ambiente ou **OAuth reaproveitando o login da CLI**.

[![CI](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/ci.yml)
[![Build](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/build.yml/badge.svg)](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/build.yml)

<p align="center">
  <img src="docs/screen-home.png" alt="AI Bridge — destinos, provedores e navegação por orquestração" width="820" />
</p>

<sub>Imagens capturadas em 2026-11-30 da UI atual (mesmo HTML/CSS/JS do app, renderizado
em Chromium). A janela nativa depende de WebView2/pythonnet e não abre no ambiente de
CI desta sessão — ver [docs/engineering/HOMOLOGATION.md](docs/engineering/HOMOLOGATION.md).</sub>

---

## Estado desta versão (snapshot de 2026-11-30)

Duas coisas diferentes, e vale não confundi-las:

| O quê | Estado |
|---|---|
| **Publicado** no release `latest` | build de **2026-11-06**, anterior ao ciclo C: sem as telas Revisões/Workflows/MCP, sem `handoff`/`review`/`consensus`/`workflow`/`workspaces`, sem o binário de CLI |
| **Nesta branch** (`feat/agent-orchestration`) | ciclos A, B e C completos; 999 testes; dois binários; **não publicado** |
| PyPI | **nada publicado** (`dz23aibridge` responde 404) |
| Instalador NSIS | script pronto, **não construído** (falta `makensis`) |

Se você baixar o `AI-Bridge-Setup.exe` do release hoje, recebe o build antigo. Os
recursos descritos abaixo que dependem do ciclo C só existem nesta branch.

## O que é

**AI Bridge** é um aplicativo desktop (Windows, macOS e Linux) que roda um proxy HTTP em
`127.0.0.1` e fala o protocolo de cada cliente:

```
Claude Code / Claude Desktop ──(Anthropic Messages)──┐
Codex Desktop ───────────────(OpenAI Responses)──────┤──►  AI Bridge  ──►  Provedor
Outros clientes ─────────────(OpenAI Chat)───────────┘    127.0.0.1
```

## Recursos

- **Provedor em um clique, sem chave**: se você já entrou com `codex` ou `claude`,
  a tela inicial oferece "usar um login que já existe". O provedor nasce com os
  modelos que a própria CLI conhece (12 do Codex, vindos do `models_cache.json`;
  25 do Claude, lidos do binário instalado) e a credencial vem do seu login
- **Diagnóstico antes de tentar**: cada provedor mostra credencial
  (válida/expirada/ausente), validade e a URL exata do request — na tela e em
  `ai-bridge providers check`. Nenhuma chamada de inferência é feita para isso
- **Autenticação em três modos por provedor**
  - API key no keyring do sistema (nunca em arquivo)
  - variável de ambiente (`env_key`, estilo DeepSeek Harness)
  - **OAuth**: reutiliza a sessão de `codex`, `claude`, `gemini`, `gcloud`, `hf`, `wrangler` e `gh`, renova no mesmo endpoint da CLI e grava de volta; se não houver sessão, faz login PKCE com callback local na URL registrada do client
- **Descoberta automática de modelos** (`GET /models`, fallback `/api/tags` do Ollama) com filtro **só gratuitos**
- **Importação do DeepSeek Harness** (`~/.dsh/profiles/<perfil>/cordis.patch.yml`) com atualização dos modelos direto na API
- **Catálogo unificado para o Codex Desktop**: um seletor só, misturando assinaturas OAuth e API keys, com conexão/desconexão reversível
- **Protocolos**: Anthropic Messages, OpenAI Chat Completions e OpenAI Responses, com *passthrough* de SSE sem retradução
- **Interface em dois passos**: escolher provedor → autenticar, com prévia dos modelos e barra fixa de ações; bandeja do sistema e atalhos
- **Gate de execução auditável**: executar exige um arquivo de política criado
  pelo humano (agentes autorizados, raízes de workspace, tetos e validade) mais
  a caixa "Autorizo esta execução" por pedido. Sem política, nada executa —
  ver [docs/engineering/EXECUTION_POLICY.md](docs/engineering/EXECUTION_POLICY.md)
- **Tela Tarefas**: fila persistente com estado por tarefa, cancelamento e uma **prévia de execução** que mostra exatamente o que rodaria (`argv`, diretório, limites, prompt por stdin). O botão *Executar* fica desabilitado nesta versão — executar exige autorização local explícita
- **Tela Agentes (descoberta)**: encontra Codex, Claude Code, Cursor, Copilot, Gemini e OpenCode no PATH, com caminho, versão e motivo quando não pode ser usado. Execução de tarefas permanece **desativada** nesta versão; a tela reporta o que existe e o que não pode ser afirmado (instalado ≠ autenticado ≠ testado)
- **Telas de orquestração (ciclo C)**: **Revisões** (findings com dedup e
  verificação de linha), **Workflows** (DAG validado, ondas, sem executar),
  **MCP** (ferramentas e estado do SDK) e seletor de **workspaces autorizados**
- **Contexto portátil e consenso**: `handoff` com redaction e hash; consenso com
  divergência registrada e **sem auto-merge**; revisão que nunca descarta achado
- **Dois executáveis**: `AI-Bridge.exe` (janela) e `ai-bridge-cli.exe` (console),
  porque binário de janela não tem `stdout` confiável — medido, ver
  [docs/RELEASE.md](docs/RELEASE.md)
- **Telas do ciclo C**: Revisões (achados com dedup e verificação de linha), Workflows
  (DAG validado em ondas) e MCP (ferramentas e estado do SDK)

<p align="center">
  <img src="docs/screen-reviews.png" alt="Tela Revisões: findings deduplicados e linha verificada" width="820" />
</p>
<p align="center">
  <img src="docs/screen-workflows.png" alt="Tela Workflows: DAG em ondas, sem execução" width="820" />
</p>

- **Testes**: 999 testes offline + 2 skips de plataforma, sem rede e sem tocar em
  credenciais reais (snapshot de 2026-11-30; a contagem viva está em
  [docs/engineering/PROGRESS.md](docs/engineering/PROGRESS.md))

<p align="center">
  <img src="docs/screen-add.png" alt="AI Bridge — assistente de provedor em 2 passos" width="820" />
</p>

## Download

Binários gerados pelo GitHub Actions a cada push na `main` (release `latest`):

| Plataforma | Arquivo | Requisitos |
|---|---|---|
| **Windows 10/11 (x64) — instalador** | [AI-Bridge-Setup.exe](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest/download/AI-Bridge-Setup.exe) | instala por usuário, atalhos no Menu Iniciar, desinstalador e autostart opcional |
| **Windows 10/11 (x64) — portátil** | [AI-Bridge-Windows.exe](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest/download/AI-Bridge-Windows.exe) | executável portátil; usa o **WebView2** (já presente no Windows 10/11) |
| **Linux (x64)** | [AI-Bridge-Linux](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest/download/AI-Bridge-Linux) | build em Ubuntu 22.04; precisa de **GTK3 + WebKitGTK 4.1** (ex.: `libwebkit2gtk-4.1-0`) |
| **macOS (Apple Silicon)** | [AI-Bridge-macOS](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest/download/AI-Bridge-macOS) | build em `macos-latest` (arm64), **não assinado** — veja abaixo |

> Não são instaladores (`.msi`/`.dmg`/`.deb`) e sim **executáveis portáteis**: baixe, coloque em
> qualquer pasta e execute. No Windows você pode criar um atalho no Menu Iniciar apontando para o `.exe`.

### Observações por sistema

- **Windows**: o `.exe` não é assinado digitalmente, então o SmartScreen pode avisar
  ("Mais informações → Executar assim mesmo"). O ícone de bandeja funciona e a janela fecha
  de verdade ao clicar em X.
- **macOS (Apple Silicon)**: binário sem assinatura/notarização. Na primeira execução use
  **clique com botão direito → Abrir**, ou remova a quarentena:
  `xattr -d com.apple.quarantine AI-Bridge-macOS`. Em Macs **Intel**, compile do código-fonte
  (o binário publicado é arm64).
- **Linux**: se o WebKitGTK 4.1 não estiver instalado:
  `sudo apt install libwebkit2gtk-4.1-0` (Ubuntu/Debian) ou o equivalente da sua distro.
- **Outras arquiteturas** (Windows ARM, Linux ARM): rode do código-fonte.

## Qual arquivo executar

| Arquivo | O que abre | Use quando |
|---|---|---|
| `AI-Bridge.exe` | **nada de console**; a interface abre no navegador (ou janela nativa, se o .NET permitir) | é este o aplicativo |
| `ai-bridge-cli.exe` | console | scripts, `doctor`, `handoff`, `mcp serve` |

Se aparecer uma janela de terminal preta ao abrir, o arquivo está errado: binário de
diagnóstico (`AI-Bridge-debug.exe`) não faz parte da entrega e é recusado pelo
empacotador. Rode `AI-Bridge.exe`.

## Modo navegador (quando a janela nativa não abre)

`pywebview` precisa do runtime .NET que o `pythonnet` carrega. Em máquina onde ele
falta, o AI Bridge **não morre**: sobe a mesma UI por HTTP em `127.0.0.1` (porta
efêmera, token na URL, cabeçalho `X-Bridge-Token` na API) e abre o navegador.

```text
WARNING:ai_bridge:janela nativa indisponível (RuntimeError: Failed to resolve
Python.Runtime.Loader.Initialize); abrindo no navegador
AI Bridge rodando em http://127.0.0.1:60198/?t=...
```

Mesma interface, mesmos métodos do backend, mesma política: nada executa sem
política e aprovação. Diferença: os botões de janela (minimizar/fechar) viram
no-op, porque quem manda ali é o navegador.

Para forçar esse modo mesmo numa máquina com janela nativa disponível:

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
python -m pytest tests -q     # 999 passed, 2 skipped (snapshot 2026-11-30)
```

## Fallback entre provedores (opt-in)

Por padrão o proxy tenta **um** provedor. Para permitir fallback em falha
transitória (5xx/429/timeout), acrescente ao `config.json`:

```json
{ "routing": { "allow_fallback": true, "max_attempts": 2 } }
```

Erro de autenticação/pedido (4xx) **nunca** troca de destino: só falha
transitória tenta o próximo provedor, e candidatos sem credencial são pulados.
Streaming não faz fallback.

## Linha de comando

São **dois binários**: `AI-Bridge.exe` abre a janela (sem console) e
`ai-bridge-cli.exe` roda a CLI. Instalado pelo pip, o comando é `ai-bridge`.
Tentar CLI pelo binário de janela **não funciona** — sem console não há `stdout`
confiável (medido: `doctor --json` travou com exit -1 e zero bytes).

```powershell
ai-bridge doctor                  # ambiente, versões e agentes descobertos
ai-bridge agents list --json      # descoberta (sem executar nada)
ai-bridge jobs list --json        # fila persistente de tarefas
ai-bridge jobs status <id>        # estado de um job
ai-bridge jobs result <id>        # resultado (a saída não é persistida por padrão)
ai-bridge jobs cancel <id>        # pede cancelamento
ai-bridge jobs prune --older-than 30 --dry-run   # limpeza de jobs concluídos
ai-bridge providers check                 # credencial, validade e URL do request
ai-bridge providers check codex --json    # um provedor, formato de script
ai-bridge config export --out backup.json # provedores e preferências (sem chaves)
ai-bridge config import backup.json       # mescla, com backup do arquivo atual
```

Exit codes: `0` sucesso · `1` erro · `2` uso inválido · `3` não encontrado ·
`4` bloqueado por política. A saída é sempre UTF-8 e nunca contém credenciais.

## Instalador (Windows)

```powershell
pyinstaller build.spec                 # dist/AI-Bridge.exe      (janela)
pyinstaller build_cli.spec             # dist/ai-bridge-cli.exe  (console)
python scripts/build_installer.py      # dist/AI-Bridge-Setup.exe
python scripts/build_release_candidate.py --out release   # portátil + SBOM + checksums
```

Requer **NSIS 3** (`winget install NSIS.NSIS`). Sem ele, o script termina com
`exit 4` e a instrução de instalação — nunca gera artefato pela metade.
Instalação por usuário (`%LOCALAPPDATA%\Programs`), atalhos no Menu Iniciar,
desinstalador e autostart opcional; as configurações em `~/.ai-bridge` são
preservadas na desinstalação.

## MCP (opcional)

O AI Bridge pode ser consumido por qualquer cliente MCP via **stdio**:

```powershell
pip install "dz23aibridge[mcp]"
ai-bridge mcp serve          # stdout é exclusivamente protocolo
ai-bridge handoff export --objective "revisar X" --out h.json   # contexto redigido
ai-bridge handoff validate h.json
ai-bridge review check findings.json --workspace . --fail-on high   # dedup + verificação de linha
ai-bridge consensus check opinions.json --markdown   # divergência e confiança
ai-bridge workflow validate workflow.json --markdown   # DAG, ondas, sem execução
ai-bridge workspaces add . --label "Projeto"   # autoriza um diretório
```

Ferramentas (todas com prefixo `bridge_`):

| Ferramenta | Tipo | O que faz |
|---|---|---|
| `bridge_health` | leitura | versão, plataforma, caminho do banco de jobs |
| `bridge_list_agents` | leitura | agentes descobertos, com estado e versão |
| `bridge_agent_capabilities` | leitura | flags realmente presentes no `--help` da CLI |
| `bridge_jobs_list` | leitura | fila persistente |
| `bridge_job_status` | leitura | estado de um job |
| `bridge_job_result` | leitura | resultado (a saída não é persistida) |
| `bridge_job_cancel` | mutação | pede cancelamento de um job existente |
| `bridge_submit_job` | mutação | **bloqueado** enquanto a execução está desligada |

Execução exige política local e confirmação humana — o modelo nunca autoriza a
própria execução.

## Provedores suportados

**API key / variável de ambiente**: DeepSeek, OpenAI, Anthropic, Google Gemini, Groq, Mistral,
OpenRouter, Together, Ollama (local), Ollama Cloud, Xiaomi MiMo, Moonshot/Kimi, Zhipu GLM,
xAI Grok, LiteLLM Gateway e **qualquer endpoint OpenAI/Anthropic-compatible**.

**OAuth (reaproveita a CLI)**: Codex/ChatGPT, Claude Code, Gemini CLI, gcloud ADC,
Hugging Face, Cloudflare Wrangler e GitHub Copilot.

## Destinos suportados

| Destino | Protocolo | Como conecta |
|---|---|---|
| **Claude Code** | Anthropic | `ANTHROPIC_BASE_URL` + `ANTHROPIC_API_KEY` |
| **Claude Desktop** | gateway 3P | perfil reversível em `%LOCALAPPDATA%\Claude-3p\configLibrary` |
| **Codex Desktop** | OpenAI Responses | provider local + catálogo JSON unificado, alternável em um clique |

## Segurança

- Chaves nunca vão para `~/.ai-bridge/config.json`; ficam no keyring, em variável de ambiente ou no arquivo da própria CLI (OAuth).
- Proxy exclusivamente em `127.0.0.1`.
- A UI recebe apenas booleanos de estado (`has_key`, `connected`), nunca o segredo.
- Login OAuth restrito a loopback, `state` de uso único e servidor encerrado ao final.

## Documentação

- [docs/OAUTH.md](docs/OAUTH.md) — fontes OAuth, refresh, PKCE, limitações e como criar um adaptador.
- [docs/AUDITORIA.md](docs/AUDITORIA.md) — guia para auditoria independente do repositório.
- [docs/PROGRESS.md](docs/PROGRESS.md) — ondas, evidências e critérios de aceite da edição Professional.
- [docs/INSTALL-WINDOWS.md](docs/INSTALL-WINDOWS.md) — instalação, instalador e desinstalação no Windows.
- [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) — matriz de capacidades por provedor (só anuncia o que foi verificado).

## Estrutura

```
ai_bridge/
├── proxy.py        # rotas Anthropic/OpenAI e passthrough SSE
├── oauth.py        # fontes de credencial (codex, claude, gemini, gcloud, hf, cf, copilot)
├── oauth_login.py  # login PKCE com callback local
├── discovery.py    # descoberta de modelos e marcação de gratuitos
├── dsh_import.py   # importação do perfil do DeepSeek Harness
├── config.py       # provedores, keyring, env_key
├── codex.py        # integração reversível com o Codex Desktop
├── claude_code.py  # env vars do Claude Code
├── claude_desktop.py # perfil do Claude Desktop
├── bridge.py       # API JS↔Python da interface
├── agent_registry.py # descoberta read-only de CLIs de agente
├── agents.py       # runner experimental (execução desligada na UI)
├── agent_jobs.py   # store SQLite de jobs (WAL, migrações, cancelamento)
└── ui/             # index.html, app.css, app.js
tests/              # 999 testes offline (+2 skips de plataforma)
```

## Licença

MIT
