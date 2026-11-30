# ARCHITECTURE — mapa de dependências frontend → pywebview → bridge → serviço

Documento de referência. Descreve o caminho real de cada ação da interface até o
serviço que a executa, para que mudanças na UI não quebrem o backend por engano.
Atualizado após os ciclos A e B (F2–F4) e UX1.

## Camadas

```
ai_bridge/ui/index.html + app.js + app.css
        │  window.pywebview.api.<método>(...)
        ▼
ai_bridge/bridge.py  — classe Bridge (API JS↔Python)
        │  chamadas diretas de função
        ├──► proxy.py ......... servidor Flask 127.0.0.1
        ├──► config.py ........ config.json + keyring
        ├──► oauth.py ......... credenciais e refresh
        ├──► oauth_login.py ... PKCE com callback loopback
        ├──► claude_code.py / claude_desktop.py (+gateway) / codex.py
        ├──► launchers.py ..... abrir/reiniciar clientes
        ├──► discovery.py ..... GET /models do provedor
        ├──► dsh_import.py .... perfil do DeepSeek Harness
        ├──► eventlog.py ...... log de metadados com rotação
        ├──► agent_registry.py  descoberta read-only de CLIs          (UX0)
        ├──► agent_jobs.py .... fila persistente (SQLite, WAL)        (F3)
        ├──► runtime.py ....... única porta de execução               (UX1)
        │      ├── execution_policy.py  política fail-closed          (UX1)
        │      └── supervisor.py ....... fila, lease, heartbeat       (F3)
        │             └── adapters/process_runner.py  Popen sem shell (F3)
        ├──► adapters/ ........ contrato, capacidades e resolução      (F2)
        └──► cli.py / mcp_server.py  superfícies externas             (F4)
```

Fora do caminho da UI: `cli.py` (console script) e `mcp_server.py` (stdio)
consomem os mesmos serviços e **não** importam `bridge.py`.

## Mapa ação → handler → API → serviço

| Ação na UI | Handler em `app.js` | `api('...')` | Método em `bridge.py` | Serviço/efeito |
|---|---|---|---|---|
| Abrir tela Agentes (menu ou teclado) | listener em `btn-agents` → `go('agents')` | — | — | render local |
| Renderizar agentes | `renderAgents()` | `get_agents` | `Bridge.get_agents` | `agent_registry.discover()` (somente leitura) |
| Atualizar agentes | `btn-refresh-agents` → `renderAgents(true)` | `get_agents(force)` | idem | re-probe `--version` |
| Conectar destino | pílula `pill-bridge` | `activate_target` | `Bridge.activate_target` | preflight → `claude_code`/`claude_desktop`/`codex` + `launchers` |
| Salvar provedor | submit do `add-form` | `add_provider` | `Bridge.add_provider` | `config.add_provider` + keyring |
| Testar provedor | `btn-test` | `test_provider` | `Bridge.test_provider` | `httpx` para `{base_url}/models` ou `oauth.resolve` |
| Buscar modelos | `btn-fetch-models` | `fetch_models` | `Bridge.fetch_models` | `discovery.fetch_models` |
| Login OAuth | `btn-oauth-login` | `get_oauth_login_url` | `Bridge.get_oauth_login_url` | `oauth_login.begin` + navegador |
| Monitoramento | `btn-monitor` | `get_metrics` | `Bridge.get_metrics` | `proxy.get_metrics` |
| Logs | `btn-logs` | `get_logs` | `Bridge.get_logs` | `eventlog.read_recent` |
| Configurações | `btn-settings` | `get_settings` / `set_setting` | `Bridge.get_settings`/`set_setting` | `config.get_settings` + autostart HKCU |
| Abrir Tarefas | listener em `btn-jobs` → `go('jobs')` | `get_jobs` | `Bridge.get_jobs` | `agent_jobs.JobStore.list` (metadados) |
| Cancelar tarefa | `data-cancel` | `cancel_job` | `Bridge.cancel_job` | `JobStore.cancel` → `cancel_requested` |
| Pré-visualizar execução | `btn-preview-run` | `preview_agent_run` | `Bridge.preview_agent_run` | `execution.prepare_request` + `plan_run` (**não executa**) |
| Executar (bloqueado por padrão) | `btn-execute-run` + `run-approve` | `submit_agent_run` | `Bridge.submit_agent_run` | `runtime.submit` → política + aprovação → supervisor |

Regra que a tabela evidencia: **nenhuma tela fala com arquivo, rede ou subprocesso
diretamente**. Todo efeito passa por um método de `Bridge`.

## Tela Agentes (UX0)

```
index.html  <section data-screen="agents">
            #btn-agents (nav) · #agents-summary · #agents-error (+retry) · #agents-list
app.js      renderAgents(force) → api('get_agents', force)
bridge.py   Bridge.get_agents(force) → agent_registry.discover(force)
agent_registry.py
            SPECS (6 agentes) → _describe() → which() + _probe_version()
            contrato ai_bridge.agents/v1, cache 30 s, nunca executa tarefa
```

Contrato por agente (campos que a UI pode exibir):

```
id, label, description, docs, platforms, platform_supported,
installed, path, version, version_status, version_detail,
auth{status,probe}, connected, tested, execution{enabled,reason},
capabilities{discover,review,delegate}, state, reason
```

`state` ∈ `discovered | unavailable | wrapper_rejected | unsupported_platform`.

A partir de UX1, execução **não** é mais uma constante: `execution.enabled` reflete
a política (`ai_bridge.policy/v1`). Sem arquivo de política, permanece `false`;
com política habilitada, ainda exige aprovação por pedido em `runtime.submit`.

## Tela Tarefas (UX1) e caminho de execução

```
index.html  #jobs-list (aria-live) · #run-preview · #run-approve · #btn-execute-run
app.js      renderJobs() → api('get_jobs')          (auto-refresh 2,5 s com job ativo)
            renderRunPreview() → api('preview_agent_run')
            submitRun() → api('submit_agent_run', ..., aprovado)
bridge.py   Bridge.get_jobs / cancel_job / preview_agent_run / submit_agent_run
runtime.py  submit(): política → prepare_request → plan_run → supervisor.submit
supervisor  fila FIFO, claim atômico, lease + heartbeat, cancelamento confirmado
process_runner  Popen(shell=False), prompt por stdin, saída limitada, árvore morta
agent_jobs  só metadados: prompt e saída nunca são persistidos
```

Regra que este caminho evidencia: **nada executa sem política habilitada e
aprovação explícita**; a UI nunca chama subprocesso.

## Riscos arquiteturais conhecidos

1. `bridge.py` acumula responsabilidades (janela, estado, provedores, destinos,
   tarefas). Candidato a fatiamento em serviços lógicos.
2. **`routing.py` não é importado por ninguém** (verificado: nenhum `import
   routing` no pacote). A seleção efetiva é por prefixo de modelo em
   `proxy._select_target`. Consequência: o *fallback* autorizado que o V4 cita
   **não está integrado** — a política existe e é testada, mas o proxy nunca a
   consulta. Registrado como dívida, não como funcionalidade.
3. ~~A1: `_preflight_active_provider` recusava OAuth/`env_key`~~ — **corrigido**
   no ciclo A; o guard agora exige *credencial utilizável*, não `api_key`.
