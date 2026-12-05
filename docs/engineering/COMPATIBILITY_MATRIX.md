# COMPATIBILITY_MATRIX — paridade com codex-plugin-cc e adaptadores de agente

Taxonomia única: **SUPPORTED** · **UNSUPPORTED** · **UNKNOWN**.
Nenhuma célula é SUPPORTED sem teste executado.

> Escopo desta sessão: ciclo **A/UX0**. Execução de agente está desligada por
> política; a matriz registra o que existe hoje e o que depende de F2–F5.

> **Verificação corrente (2026-12-05, HEAD da branch verificável por `git rev-parse HEAD`):** no Windows local, o
> `cursor-agent.cmd` autenticado pelo operador foi resolvido com segurança para
> o `node.exe`/`index.js` versionado, sem executar `.cmd` ou PowerShell. O catálogo
> reporta `cursor=discovered`, versão `2026.11.22-e9042b2`, via `node-shim`.
> Autenticação continua `UNKNOWN`: o Cursor não expõe subcomando oficial de status;
> o login informado pelo operador não é convertido em homologação live.
>
> O Qoder CLI também foi encontrado fora do `PATH`, em
> `~/.qoder/bin/qodercli/qodercli.exe`, e o catálogo reporta
> `qoder=discovered`, versão `1.1.106`, via `native`. Isso confirma instalação e
> versão, não autenticação nem execução live.
>
> `current-head: branch-tip; current-ci: workflow`

## 1. Paridade funcional — codex-plugin-cc → AI Bridge

Referência de comportamento: plugin oficial da OpenAI para Claude Code
(`review`, `adversarial-review`, `rescue`, `transfer`, `status`, `result`,
`cancel`, `setup`, `background`, `review gate`, slash commands).
Não copiamos código nem alegamos afiliação; comparamos **capacidades**.

| Capacidade oficial | Adaptador AI Bridge | Ação na UI | CLI/MCP | Teste | Resultado | Lacuna |
|---|---|---|---|---|---|---|
| REVIEW (diff real, somente leitura) | nenhum | — | — | — | **UNKNOWN** | Depende de F5 (UX2) |
| ADVERSARIAL REVIEW | nenhum | — | — | — | **UNKNOWN** | Depende de F5 (C) |
| RESCUE / DELEGATE | `agents.delegate` (experimental, sem UI) | — | — | `tests/test_f1_hardening.py` | **UNSUPPORTED** como produto | Execução desligada; falta supervisor e aprovação |
| TRANSFER (contexto portátil) | nenhum | — | — | — | **UNKNOWN** | Depende de F5 |
| STATUS (jobs persistentes) | `agent_jobs.JobStore.list()` | — | — | `test_f1_hardening.py::test_list_*` | **UNSUPPORTED** na UI | Store pronto; falta tela e job runner |
| RESULT | nenhum | — | — | — | **UNKNOWN** | Depende de F3 |
| CANCEL (árvore de processos) | `agents._terminate_tree` + `JobStore.cancel/confirm_cancelled` | — | — | `test_terminate_tree_kills_a_real_process_and_confirms`, `test_posix_*`, `test_delegate_timeout_*` | **SUPPORTED** no núcleo (Windows: `taskkill /T`; POSIX: process group) | Sem botão/CLI ainda; Job Object nativo não implementado |
| SETUP / DOCTOR | `agent_registry.discover` | **Tela Agentes** (descoberta, versão, caminho, motivo) | — | `tests/test_agent_registry.py` (21), `tests/test_ui_agents.py` (15) | **SUPPORTED** (descoberta) | Sem `doctor` de autenticação |
| BACKGROUND (job sobrevive à janela) | nenhum supervisor | — | — | — | **UNKNOWN** | Depende de F3 |
| REVIEW GATE opt-in | nenhum | — | — | — | **UNKNOWN** | Depende de F5 |
| PLUGINS / SLASH COMMANDS | nenhum | — | — | — | **UNSUPPORTED** nesta versão | Sem plugin SDK instalado |

## 2. Matriz por adaptador de agente (P0)

Estado medido nesta máquina (Windows 11, Python 3.12.10) com
`agent_registry.discover(force=True)`. **Descobrir não é autenticar nem executar.**

| Agente | Descoberta | Versão | Autenticação | Execução | Evidência |
|---|---|---|---|---|---|
| Codex CLI | `discovered` via **node-shim** (`codex.CMD` → `codex.js`) | `codex-cli 0.171.0` | UNKNOWN | desligada | `exec`, `review`, `doctor`, `mcp`, `--sandbox`, `--model`, `--cd` observados no `--help` real (digest `94e21bb1…`) |
| Claude Code | `discovered` via **nativo** (`claude.CMD` → `claude.exe`) | `2.1.332 (Claude Code)` | UNKNOWN | desligada | `-p`, `--print`, `--output-format`, `--allowedTools`, `--add-dir` observados (digest `6fb1f883…`) |
| Cursor CLI | `discovered` via **node-shim** (`cursor-agent.cmd` → launcher versionado) | `2026.11.22-e9042b2` | UNKNOWN | desligada | `cursor-agent --version`; resolução segura coberta por `test_cursor_versioned_launcher_resolves_without_shell` |
| GitHub Copilot CLI | `discovered` (`copilot-shim\copilot.EXE`) | erro (`exit 127`) | UNKNOWN | desligada | idem |
| Gemini CLI | `unavailable` | — | UNKNOWN | desligada | idem |
| OpenCode | `unavailable` | — | UNKNOWN | desligada | idem |

Consequência honesta: **nenhum agente P0 é executável hoje** (execução
desligada por política), mas os dois mais importantes passaram de
`wrapper_rejected` a `discovered` com versão real, depois de o Adapter SDK (F2)
resolver shims do npm **sem executar shell**: `codex.cmd` → `node codex.js`,
`claude.cmd` → `claude.exe` nativo.

### Como o wrapper é tratado (F2)

No Windows, `npm` instala `codex.cmd`/`claude.cmd`. Executá-los exigiria
`cmd.exe`, reabrindo superfície de injeção. O Adapter SDK **lê o shim como
texto** e extrai o destino real: script `.js/.mjs/.cjs` (lança `node <script>`,
preferido) ou `.exe/.com` embutido no pacote (lança direto). O shim em si nunca
é executado.

Recusas explícitas: destino inexistente, fora do diretório do shim (`..`),
ambíguo (mais de um destino), `node` ausente, shim > 64 KB. Coberto por
`tests/test_adapter_wrappers.py` e comprovado na descoberta real acima.

## 3. Matriz de recursos do desktop (estado real)

| Recurso | Backend | UI | Estado |
|---|---|---|---|
| Gateway de provedores (API key/OAuth/cookie/env) | `proxy.py`, `oauth.py` | Provedores | SUPPORTED (pré-existente) |
| Conexão de destinos (Claude Code/Desktop, Codex) | `claude_code.py`, `claude_desktop_gateway.py`, `codex.py` | Destinos | SUPPORTED (pré-existente) — ver achado A1 corrigido |
| Descoberta de agentes | `agent_registry.py` | **Agentes** | SUPPORTED (novo em UX0) |
| Execução de agente | `agents.py` (experimental) | — | UNSUPPORTED por política |
| Jobs / tarefas | `agent_jobs.py` (store pronto) | — | UNSUPPORTED na UI |
| MCP server/client | — | — | UNKNOWN (F4) |
| Workflows / consenso | — | — | UNKNOWN (F5) |



## Capacidades verificadas por versão (F2)

`agent_registry.probe_capabilities(id)` lê o `--help` real da CLI instalada e
devolve `True`/`False`/`None` por flag **declarada** — `None` quando não houve
help. Nada é inferido de documentação ou de memória.

Guard-rails testados:

- flag não declarada nunca aparece no resultado (não inventamos superfície);
- flags de bypass de permissão/sandbox (`--dangerously-skip-permissions`,
  `--allow-dangerously-skip-permissions`, `--dangerously-bypass-approvals-and-sandbox`,
  `--yolo`, `--full-auto`, `--no-sandbox`, `--bypass-approvals`) são **removidas**
  das candidatas e, se a CLI as oferecer, entram apenas em `forbidden_present`;
- `execution_enabled` é sempre `false` no payload.

Medição real nesta máquina:

```
codex  help ok 6185 bytes  -> exec ✓ review ✓ doctor ✓ mcp ✓ --sandbox ✓ --model ✓ --cd ✓
                              forbidden_present: --dangerously-bypass-approvals-and-sandbox
claude help ok 22345 bytes -> -p ✓ --print ✓ --output-format ✓ --allowedTools ✓ --add-dir ✓
                              forbidden_present: --allow-dangerously-skip-permissions,
                                                  --dangerously-skip-permissions
cursor não instalado       -> help: not_launchable, flags None
```

## Contrato de execução (F2) — descrito, não executado

`ai_bridge/adapters/execution.py` (`ai_bridge.run/v1`) monta o argv final a
partir do `LaunchPlan` + flags **observadas**, e para aí: `EXECUTION_ENABLED`
é `False` e todo payload sai com `executed: false`.

| Regra | Efeito |
|---|---|
| modo `review` só existe onde há subcomando de revisão verificado | Codex: `codex review -` (confirmado no `--help`); Claude: `Unsupported` |
| modo `delegate` | Codex: `codex exec -`; Claude: `-p <prompt>` |
| prompt por stdin quando a CLI documenta `-` | mitiga S5: prompt deixa de aparecer em `argv` no Codex |
| flag exigida não observada | `Unsupported` com a lista de flags faltantes |
| consentimento, workspace existente, allowlist, limites | validados antes de qualquer plano |
| UNC, workspace inexistente, timeout/limite fora da faixa | recusados |

Modos reportados pelo probe (derivados das flags observadas, nesta máquina):

```
codex  -> {'review': True, 'delegate': True}
claude -> {'delegate': True}          (sem modo review: não simulamos)
```

## Catálogo ampliado e sondagem em paralelo (2026-11-30)

Seis agentes a mais no catálogo: **Aider**, **Qoder**, **Windsurf**, **Amp**,
**Cline**, **Continue**. Desses, só o Aider estava instalado nesta máquina e não
aparecia — o app só conhecia codex, claude, cursor, copilot, gemini e opencode.

| Agente | Nesta máquina | Execução |
|---|---|---|
| codex | 0.172.0 | adaptador |
| claude | 2.1.332 | adaptador |
| copilot | 1.0.117 | descoberta |
| gemini | 0.71.1 | descoberta |
| opencode | 1.19.6 | descoberta |
| aider | 0.86.2 | **execução** — `--message` + `--yes-always` (2026-12-01) |
| qoder, windsurf, amp, cline, continue | não instalados | descoberta |

### Defeitos que apareceram ao ampliar

1. **Timeout curto para CLIs lentas.** `aider --version` leva 25,8 s na primeira vez e
   7,3 s quentes; `gemini` 14 s / 7,9 s. Com 6 s de limite, o app dizia "versão não
   lida" para CLI instalada e funcionando. Limite passou a 10 s.
2. **Descoberta sequencial.** 12 agentes em fila gastavam 27,2 s. Agora sondam em
   paralelo (até 8 threads, ordem preservada): **9,1 s** na primeira e **0,1 s** com
   cache.
3. **Cache de versões em disco** (`~/.ai-bridge/agent-versions.json`, validade 7 dias)
   para não pagar a leitura a cada visita. `force=True` (botão Atualizar) ignora o
   cache de propósito.
4. **Teste que lia estado do host:** o cache recém-criado vazava entre testes; passou a
   ser isolado no `conftest` via `AI_BRIDGE_VERSION_CACHE`.

### Invariante ajustado

Antes: `SPECS == COMMANDS` (todo agente descoberto tinha adaptador). Com agentes
apenas-descoberta, a regra correta é `COMMANDS ⊆ SPECS`: o runner continua proibido de
oferecer agente desconhecido, mas descobrir não obriga a executar. Sem adaptador, a
execução falha com `agente sem adaptador de execução` — mensagem já existente.

Em 2026-12-01 `aider` e `vibe` ganharam adaptador **com evidência** (flags lidas no `--help`
instalado); `qoder`, `rea-agents`, `windsurf`, `amp`, `cline` e `continue` continuam apenas
descoberta porque não declaram flag não interativa.

### Segunda varredura: Qwen Code e REA Agents (2026-11-30)

Varredura por nome em todos os diretórios de instalação (npm global, `~/.local/bin`,
`Programs`, `WindowsApps`, cargo, bun) encontrou dois agentes que faltavam:

| Agente | Versão | Estado |
|---|---|---|
| **Qwen Code** (`qwen`) | 0.29.1 | instalado, descoberta |
| **REA Agents** (`rea-agents`) | 6.10.1 | instalado, descoberta |

Resultado final nesta máquina: **8 encontrados** de 14 no catálogo — codex, claude,
copilot, gemini, opencode, aider, qwen, rea-agents.

Também há `chatgpt-desktop.exe` instalado. **Não** foi adicionado como destino: o app
do ChatGPT para desktop não aceita endpoint próprio, então prometer integração ali
seria promessa falsa. Fica registrado como observação, não como pendência.

## Descoberta automática (2026-11-30)

Catálogo fixo não acompanha o ecossistema: nesta máquina havia **nove** CLIs de agente
e o app só conhecia seis. Agora, além das curadas (rótulo + documentação), o app
varre os diretórios de instalação e reconhece pelo nome qualquer CLI de agente:

`%APPDATA%\npm`, `%LOCALAPPDATA%\pnpm`, `%LOCALAPPDATA%\Programs`,
`%LOCALAPPDATA%\Microsoft\WindowsApps`, `~/.local/bin`, `~/.cargo/bin`,
`~/.bun/bin`, `~/.deno/bin`.

Léxico reconhecido inclui: agent, aider, cline, roo, kilo, bolt, devin, goose, crush,
plandex, chatgpt, tongyi, qwen, kimi, moonshot, deepseek, mistral, vibe, ollama, tabby,
cody, continue, gemini, copilot, opencode, amp, qoder, windsurf, zed, grok, codex,
claude, cursor, llm, gpt.

Duas proteções aprendidas na prática:

1. **auxiliares não são agentes** — o pacote do Codex instala
   `codex-chrome-native-host` e `codex-core-command-runner`; ambos viravam "agente"
   com versão ilegível. Nomes com host/runner/service/daemon/helper/sandbox/setup/
   install/update/native/chrome/mcp/proxy/server/worker/plugin são descartados;
2. **binário curado fora do PATH não some** — a varredura só pula um nome curado se o
   `which` realmente o encontra.

Estado nesta máquina: **9 encontrados de 19** — codex 0.172.0, claude 2.1.332,
copilot 1.0.117, gemini 0.71.1, opencode 1.19.6, aider 0.86.2, qwen 0.29.1,
rea-agents 6.10.1 e **Mistral Vibe 3.1.5** (`vibe`).

Controle: `AI_BRIDGE_AGENT_AUTOSCAN=0` desliga; `AI_BRIDGE_AGENT_SCAN_DIRS` fixa os
diretórios (usado nos testes, que não podem depender da máquina).

### Kimi Code: instalado fora do PATH (2026-11-30)

O Kimi Code se instala em `~/.kimi-code/bin/kimi.exe`, **fora do PATH** — o `which`
nunca o encontraria, e a tela dizia "não instalado" para uma CLI logada e funcionando.

Correções:

1. a varredura passou a olhar também `~/.<app>/bin` para diretórios cujo nome sugere
   agente (`~/.kimi-code`, `~/.qwen`, `~/.vibe`, ...);
2. `AgentSpec.path_hint` guarda o caminho achado e `_describe` o usa **antes** do
   `which` — sem isso o binário aparecia na varredura e sumia na hora de descrever.

Resultado: **Kimi Code 2.8.1 detectado**, e nesta máquina o app passou a encontrar
**10** agentes: codex 0.172.0, claude 2.1.332, copilot 1.0.117, gemini 0.71.1,
opencode 1.19.6, aider 0.86.2, qwen 0.29.1, rea-agents 6.10.1, Mistral Vibe 3.1.5 e
Kimi Code 2.8.1.

### Falsos positivos excluídos do léxico (2026-11-30)

Varredura completa no perfil do usuário (23 candidatos) mostrou o risco de a
descoberta automática chamar de "agente" o que é runtime ou editor:

| Nome | O que é | Decisão |
|---|---|---|
| `ollama` | servidor local de modelos | fora do léxico |
| `lmstudio` | app de modelos | fora do léxico |
| `zed`, `cursor` (editor), `vscode` | editores | fora do léxico |
| `llm` | CLI de prompt, não de código | fora do léxico |
| `codex-command-runner`, `codex-chrome-native-host`, `codex-windows-sandbox-setup`, `aider-install`, `vibe-acp`, `vibe-app-server`, `cursor-tunnel` | auxiliares de outro programa | fora pelo filtro de auxiliares |

`cursor` continua no catálogo como **spec curada** (Cursor CLI, binários `cursor-agent`
/ `cursor`): o que não entra é o executável do editor, que abre arquivos e não é agente.

Estado: 19 specs curadas, **10 encontradas** nesta máquina, 0 automáticas — todo
binário detectado já tinha spec. O mecanismo automático fica para o que vier depois.


## Instalação facilitada (2026-12-01)

A tela de Agentes passou a mostrar, por CLI, o **comando oficial de instalar** e o
**comando oficial de login**, com um botão de verificar que roda a descoberta de novo.

Regras que o produto cumpre:

* comando copiado da documentação oficial, com a URL na ficha; **sem página oficial o campo
  fica vazio** e a ficha mostra "sem comando oficial" (qoder, windsurf, rea-agents hoje);
* o app nunca inventa `npm i -g`, `irm`, `curl` ou `brew`;
* instalador que é **script remoto** (`curl … | bash`, `irm … | iex`) aparece para copiar e
  **não** é executado;
* instalar roda com lista de argumentos fixa, `shell=False`, sem elevação e só depois de
  confirmação explícita em dois passos;
* **código 0 do instalador não marca a CLI como instalada**: quem decide é a descoberta, que
  procura o binário de novo (remover o binário do PATH devolve a ficha para "não instalado");
* `mistral` e `vibe` viraram **um registro** (o binário é o mesmo; havia duas fichas);
* login é interativo: o app abre a CLI em terminal próprio e não lê stdout, não captura
  senha e não grava sessão;
* instalar e entrar **não** ligam a política de execução e não chamam `submit_agent_run`.

Estado por CLI (comando oficial verificado em 2026-12-01):

| CLI | Instalar | Login |
|---|---|---|
| codex | `npm install -g @openai/codex` | `codex login` |
| claude | `npm install -g @anthropic-ai/claude-code` | `claude auth login` |
| cursor | script oficial (macOS/Linux) | `cursor-agent login` |
| copilot | `npm install -g @github/copilot` | `gh auth login` (depende do gh) |
| gemini | `npm install -g @google/gemini-cli` | primeiro uso (OAuth no navegador) |
| opencode | `npm install -g @opencode/cli` / script | `opencode auth login` |
| aider | `python -m pip install aider-install` | — (autentica por chave) |
| vibe | script oficial (macOS/Linux) | primeiro uso |
| amp | script oficial (macOS/Linux) | `amp login` |
| cline | `npm install -g cline` | `cline auth` |
| continue | `npm install -g @continuedev/cli` | `cn login` |
| qwen | `npm install -g @qwen-code/qwen-code@latest` | primeiro uso |
| kimi | script oficial (PowerShell/shell) | primeiro uso |
| grok | script oficial (PowerShell/shell) | — |
| crush | `winget install charmbracelet.crush` (Windows) | — |
| goose | `brew install block-goose-cli` (macOS/Linux) | — |
| auggie | `npm install -g @augmentcode/auggie` | — |
| droid | script oficial (PowerShell/shell) | — |
| plandex | script oficial (macOS/Linux) | — |
| openhands | `pip install openhands-ai` | — |
| cody | `npm install -g @sourcegraph/cody` | — |
| qodo | script oficial (PowerShell/shell) | `qodo login` |
| devin | script oficial (macOS/Linux) | — |
| qoder · windsurf · rea-agents | **sem comando oficial** (nenhuma doc de instalação por CLI localizada) | — |
