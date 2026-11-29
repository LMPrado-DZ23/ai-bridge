# SECURITY_AUDIT — F0/F1 e audit do runner experimental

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
| A2 | Baixo | `compat.py` declara `responses` para Claude OAuth | ABERTO (doc) |
| A3 | Baixo | `open_url` aceita `http://localhost` arbitrário | ABERTO |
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

### A2 — matriz de compatibilidade incoerente
`ai_bridge/compat.py:61-65` declara `'Claude (OAuth)': responses=True`, mas essa
fonte usa protocolo `anthropic` (`oauth.py:288`) e é encaminhada para `/messages`
(`proxy.py`, ramo de passthrough anthropic). A matriz promete um caminho que o
código não exercita.

### A3 — allowlist assimétrica de URLs
`bridge.open_external` restringe a duas URLs; `bridge.open_url` aceita qualquer
`http://localhost*`. Inconsistente, sem exploração conhecida (uso interno).

## Não verificado

- Nenhum teste real contra provedores com credencial (sem autorização de custo).
- Nenhuma execução de agente real (gate do ciclo UX1).
- Wrappers `.ps1` não foram executados; a recusa é por decisão de projeto.
