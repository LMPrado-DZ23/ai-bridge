# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/);
versionamento [SemVer](https://semver.org/lang/pt-BR/).

## [Unreleased]

> **Nada foi publicado no PyPI ainda.** Verificado em 2026-11-30:
> `https://pypi.org/pypi/dz23aibridge/json` responde **404**. O nome está livre e a
> primeira publicação será esta — o número da versão é definido pelo
> release-please a partir dos commits convencionais.

### Adicionado

- **Responses streaming incremental:** provedores Chat Completions agora são
  traduzidos para eventos Responses durante a leitura do SSE upstream, incluindo
  deltas de texto, argumentos de ferramentas, uso e evento terminal; o bridge não
  espera mais o JSON completo antes do primeiro evento.

- **Endurecimento de transporte e autenticação:** provedores remotos configurados
  em `http://` são recusados antes de qualquer requisição; HTTP continua permitido
  para serviços loopback, como Ollama local. Configurações inválidas de rate limit
  usam o padrão seguro e nonces iguais são isolados por credencial.

- **Empacotamento Windows onedir** para GUI e CLI: Python.NET, clr_loader e WebView2
  permanecem com seus DLLs/runtime no diretório instalado, evitando a falha de inicialização
  observada no modo one-file; NSIS e portátil foram ajustados e homologados localmente.

- **Política de execução** (`ai_bridge.policy/v1`) com agentes, raízes, tetos e
  validade; aprovação humana por pedido. Sem política, execução permanece
  desligada.
- **Retenção e backpressure**: `jobs prune` e limite de fila (`max_queue`) na
  política de execução.
- **Tela Tarefas** com fila persistente, cancelamento e prévia de execução
  (argv/cwd/limites). Execução permanece desabilitada por política.
- **Servidor MCP stdio** (`ai-bridge mcp serve`) com 8 ferramentas `bridge_*`,
  somente leitura por padrão e submissão bloqueada enquanto a execução está
  desligada. SDK oficial como extra opcional.
- **CLI** `ai-bridge` com `doctor`, `agents list`, `jobs list/status/result/cancel/prune`,
  `mcp serve`, `handoff export|validate`, `review check`, `consensus check`,
  `workflow validate` e `workspaces list/add/remove`; saída JSON/legível, exit
  codes fixos e UTF-8 forçado.
- Tela **Agentes** (descoberta somente leitura): encontra Codex, Claude Code,
  Cursor, Copilot, Gemini e OpenCode, com caminho, versão e motivo quando o uso
  não é possível. Execução permanece desativada.
- `ai_bridge/agent_registry.py` — contrato versionado `ai_bridge.agents/v1`,
  cache de 30 s, recusa de wrappers `.cmd/.bat/.ps1`.
- Empacotamento para PyPI (`pyproject.toml`, console script `ai-bridge`) e
  workflow de publicação por Trusted Publishing (OIDC, sem token).
- `docs/engineering/` — baseline, arquitetura, auditoria, matriz de
  compatibilidade, roadmap, checklist de progresso e troubleshooting.
- `SECURITY.md`, `CONTRIBUTING.md`, `LICENSE` (MIT) e `README.en.md`.
- **Contexto portátil entre agentes** (`ai_bridge.handoff/v1`): objetivo, decisões,
  base SHA, arquivos autorizados, diff, testes, pendências e referências — com
  redaction de credenciais, hash SHA-256, limite de 256 KB e consentimento de
  destino. CLI: `ai-bridge handoff export|validate`.
- **Revisão estruturada** (`ai_bridge.review/v1`): findings com gravidade,
  arquivo, linha, evidência, correção e confiança; normalização de sinônimos PT/EN,
  deduplicação por impressão digital e verificação de linha que **nunca descarta**
  um achado (marca `line_out_of_range`, `missing_file`, `escapes_workspace`).
  CLI: `ai-bridge review check --workspace --fail-on`.
- **Consenso adversarial** (`ai_bridge.consensus/v1`): opiniões independentes,
  divergências nomeadas, reprovação por achado crítico mesmo com aprovação
  unânime, e **sem auto-merge** — veredito dividido é `divergent` e exige decisão
  humana. CLI: `ai-bridge consensus check`.
- **Workflow DAG declarativo** (`ai_bridge.workflow/v1`): dependências, ondas
  paralelizáveis, limites (50 tarefas, profundidade 8, 3 tentativas, concorrência
  8), detecção de ciclo, retry só com idempotência declarada e stop-gate. Recusa
  chaves como `command`/`shell`/`eval`: a especificação não carrega código.
  CLI: `ai-bridge workflow validate`.
- **Workspaces autorizados** (`ai_bridge.workspaces/v1`): cadastro validado (caminho
  real, sem duplicata, limite 20), estado git somente leitura (branch, SHA, dirty,
  worktrees) e `is_repo_root` explícito. CLI: `ai-bridge workspaces list/add/remove`;
  seletor `datalist` nas telas Tarefas e Revisões.
- **Telas Revisões, Workflows e MCP**, com painel de ferramentas e navegação por
  orquestração. Nada nelas executa agente.
- **Binário de CLI** (`ai-bridge-cli.exe`, `build_cli.spec`, `console=True`),
  separado do `AI-Bridge.exe` (GUI). Instalador embarca a CLI quando construída.
- Testes: contrato do registry, contrato de UI, hardening do runner, jobs,
  guarda de URL, empacotamento e contraste dos tokens.

### Alterado

- `JobStore.run()` removido: o caminho de execução é `runtime` + `Supervisor`.
  Os testes que dependiam dele foram substituídos pelos equivalentes no
  supervisor, e `ai_bridge.agents` deixou de ser empacotado no `.exe`.
  `agents.py` permanece no repositório e nos testes, como histórico do F1.

### Corrigido

- Cobertura: handlers do MCP deixaram de ser closures e passaram a funções de
  módulo testáveis em processo (`mcp_server.py` 29% → 82%).

- Tela Tarefas atualiza sozinha enquanto há tarefa ativa e para ao terminar.
- Jobs presos em `running` por um crash anterior viram `interrupted` na abertura;
  fechar o app para o supervisor em vez de deixá-lo órfão.

- Falhas de agente agora são classificadas (`permission`, `unauthorized`, `tls`,
  `network`, `usage`, `cancel_unconfirmed`) e exibidas na tela Tarefas — só o
  rótulo é persistido, nunca a saída.

- Preflight recusava provedor OAuth e provedor com chave só em variável de
  ambiente, impedindo conectar um destino (achado A1).
- `open_url`/`open_external` aceitavam URL por prefixo de texto
  (`.../ai-bridge-evil`); agora comparam esquema, host e fronteira de path e
  rejeitam `userinfo` (achado A3).
- `compat.py` anunciava Responses para Claude OAuth, que fala `/messages` (A2).
- Runner: saída sem limite, timeout que não matava a árvore de processos,
  workspace sem allowlist, worktree nunca limpo (S1, S2, S3, S6).
- Jobs: máquina de estados sem cancelamento/interrupção, jatos presos após
  crash, ausência de listagem, SQLite sem WAL (S7–S10).
- CI rodava `ruff format` mutando a árvore e não checava pyflakes; agora o lint
  é bloqueante, sem mutação, cobre `tests/` e as actions estão fixadas por SHA.
- Contraste: `--faint` estava em 3,76:1 e passou a ≥4,75:1 (WCAG AA).

## [1.0.0] — base herdada

> Rótulo histórico do aplicativo recebido (proxy, provedores, OAuth, descoberta).
> Não é uma versão publicada: a primeira publicação no PyPI sai deste `Unreleased`.

Versão do aplicativo recebida no início desta evolução: proxy local para
Anthropic Messages / OpenAI Chat / OpenAI Responses, OAuth reaproveitando a
sessão de CLIs, descoberta de modelos, importação do DeepSeek Harness e
integração com Claude Code, Claude Desktop e Codex Desktop.
