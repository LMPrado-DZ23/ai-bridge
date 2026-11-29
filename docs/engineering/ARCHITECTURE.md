# ARCHITECTURE — mapa de dependências frontend → pywebview → bridge → serviço

Documento de referência do ciclo UX0. Descreve o caminho real de cada ação da
interface até o serviço que a executa, para que mudanças na UI não quebrem o
backend por engano.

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
        └──► agent_registry.py  descoberta read-only de CLIs  ← NOVO (UX0)
```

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
`execution.enabled` é **sempre false** nesta versão.

## Riscos arquiteturais conhecidos

1. `bridge.py` acumula quatro responsabilidades (janela, estado, provedores,
   destinos). É o principal candidato a fatiamento em serviços lógicos.
2. `routing.py` existe mas o proxy não o usa (`docs/ROUTING.md` admite
   "integração futura"); o roteamento efetivo é por prefixo do modelo em
   `proxy._select_target`.
3. `bridge._preflight_active_provider` exige `api_key` e portanto recusa
   provedor OAuth/`env_key` — ver `SECURITY_AUDIT.md`, achado A1.
