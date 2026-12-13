# ROADMAP — ciclos A/B/C e fatias UX

Cada linha tem um critério de entrada verificável. Nada abaixo é promessa de
data; é ordem de execução.

## Ciclo A / UX0 — F0–F1 + descoberta read-only  ← esta sessão

| Fase | Entrega | Estado |
|---|---|---|
| F0 | baseline, threat model, comparação main×branch | ✅ `BASELINE.md` |
| F1 | correções P0/P1: credencial OAuth no preflight, output limitado, morte de árvore, máquina de estados, recuperação, listagem, WAL/migrações | ✅ `SECURITY_AUDIT.md` |
| UX0 | tela **Agentes** somente leitura, acessível por teclado, estados não confundidos, erro em vez de spinner | ✅ `PROGRESS.md` |

Pendências declaradas de F1 (não bloqueiam UX0, exigem F2):
Job Object nativo no Windows (hoje `taskkill /T`), estratégia segura para
`.cmd`/`.bat`, persistência de job com heartbeat/lease.

## Ciclo B — F2–F4 + UX1/UX2

| Fase | Entrega | Pré-requisito |
|---|---|---|
| F2 | Adapter SDK: lançador seguro (shim→node/exe), capacidades por `--help`, contrato de execução | ✅ entregue para Codex e Claude; demais P0 `UNSUPPORTED` até haver CLI instalada |
| F3 | Supervisor durável: fila, lease/heartbeat, cancelamento confirmado, recovery, idempotência — **fatia 1 entregue**; falta runner real de processo e CLI/MCP | ✅ fatia 1 |
| F4 | CLI (`ai-bridge doctor/agents/jobs/mcp`) + MCP stdio (`bridge_*`) | F3 |
| UX1 | Execução/delegação E2E com aprovação humana, jobs, resultado, diff e cancelamento na UI | F2+F3 |
| UX2 | Review/adversarial/rescue/status/result/cancel na UI e CLI/MCP | F4 |

## Ciclo C — F5–F9 + UX3/UX4

| Fase | Entrega |
|---|---|
| F5 | Context exchange portátil, review adversarial, consensus, DAG de workflows |
| F6 | UX3: workflows/consenso, MCP manager, plugins oficiais quando existirem |
| F7 | Gateway: ampliar provedores por interface oficial, circuit breaker, rate limit |
| F8 (parcial: instalador validado, falta build com NSIS) | Distribuição: builds por SO, instalador, upgrade/uninstall, SBOM |
| F9 | Auditoria final, documentação, release candidate |

## Regras permanentes

1. Nenhum menu decorativo: tela nova exige backend, erro tratado e teste.
2. Execução mutável só com adaptador homologado e aprovação explícita.
3. Sempre distinguir `installed` / `authenticated` / `connected` / `tested` / `unavailable`.
4. Gate só passa com comando, exit code, SHA e ambiente registrados.

## Dívida registrada (não é funcionalidade)

| Item | Estado honesto |
|---|---|
| ~~`routing.py` não integrado~~ | **resolvido**: o proxy usa `routing.resolve_order` + `attempts_allowed` em `_post_json_resilient`; padrão = 1 tentativa, fallback opt-in só em falha transitória. |
| Job Object nativo no Windows | hoje `taskkill /T`; um neto que fuja do grupo pode sobreviver. |
| SSE do adaptador Responses | **resolvido no HEAD atual**: tradução incremental durante a leitura do SSE upstream, com eventos terminais e falha de upstream preservando um único `response_id`; cobertura em `tests/test_codex_responses.py` e `tests/test_proxy.py`. |
| Token no proxy local | inexistente por desenho; o limite é o usuário, não o processo. |
