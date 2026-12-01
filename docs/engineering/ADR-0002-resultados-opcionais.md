# ADR-0002 — Resultados de tarefa opcionais (R2)

- **Data:** 2026-12-01
- **Estado:** aceita
- **Fase:** R2 de `PRODUCT_COMPLETION.md`
- **Contexto:** até aqui a saída de agente era sempre efêmera. O R2 pede histórico
  consultável, mas com consentimento, retenção, redação, cota e controle de acesso —
  e sem transformar o app em coletor de conteúdo por padrão.

## Decisão

1. **Opt-in em dois níveis.** Persistir exige `consent=True` na chamada **e**
   `settings.results.enabled` no `config.json` (padrão `false`). Faltando qualquer um,
   nada é gravado e o motivo é explícito (`consent_required` / `disabled`).
2. **Sem conteúdo sem redação.** Todo texto passa por `context_exchange.redact` antes de
   ser cifrado; o registro grava `redacted: true|false` para auditoria. A exportação
   redige **de novo** — barreira dupla.
3. **Criptografia em repouso com AES-GCM** (`cryptography`), nonce por registro. A chave
   de 256 bits fica em `~/.ai-bridge/results.key` (0600) ou no keyring **somente** com
   `AI_BRIDGE_RESULTS_USE_KEYRING=1`. Nunca dentro do banco.
4. **Banco separado**, SQLite em `~/.ai-bridge/results.db`, tabela `results` com
   `sha256` do texto claro para detectar adulteração na leitura.
5. **Limites duros:** retenção em dias (purga na gravação e na leitura), cota total e
   limite por item. Cota cheia **recusa** — nunca descarta em silêncio.
6. **Exclusão explícita:** por id, por idade (`--older-than`) ou tudo (`--all`). Sem
   escopo, a CLI sai com código de uso e não apaga nada.
7. **Acesso:** CLI como usuário do SO; API/MCP exigem o escopo `results:read` no token
   de cliente (R1). Metadados (`status`, `list`) nunca incluem conteúdo.

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| Gravar sempre e "esconder" na UI | É o oposto de consentimento; dado sensível em disco sem pedido |
| Texto claro protegido só por permissão de arquivo | Vaza em backup, sincronização e cópia de pasta |
| Chave no `config.json` | Segredo em arquivo de configuração — proibido pelo V4 |
| Descartar os mais antigos quando a cota enche | Perda silenciosa de dado do usuário |
| TTL fixo sem configuração | Retenção é decisão do usuário, não do produto |

## Consequências

- Desligado por padrão: quem quer histórico precisa ligar (Configurações ou
  `ai-bridge results enable --on`).
- Resultado acima do limite por item não é gravado; a mensagem diz o tamanho.
- Sem a chave correta o conteúdo é ilegível — trocar o arquivo de chave invalida os
  registros antigos (comportamento esperado, documentado).
- `cryptography` passa a ser dependência de runtime para este recurso; sem ela o módulo
  falha ao cifrar e **não** grava em claro.

## Verificação

`tests/test_task_results.py` (13 testes): desligado por padrão, consentimento
obrigatório, criptografia em repouso (texto não aparece no arquivo do banco), redação,
retenção, cota, limite por item, exclusão individual/lote, exportação redigida,
adulteração detectada, `status` sem conteúdo. `tests/test_cli_results.py` (5): fluxo
`status → list → show → export → delete`, códigos de saída e `enable/disable`.


## O escopo `results:read` sem rota (2026-12-01)

`ROUTE_SCOPES` declarava `/v1/results` desde o R1, mas o proxy **não tinha** essa rota: um
token com `results:read` era aceito para um endpoint que respondia 404 genérico, e a
documentação prometia acesso por API que não existia.

Agora existem:

* `GET /v1/results?limit=N` — lista metadados (sem conteúdo), respeitando `results:read`;
* `GET /v1/results/<id>` — devolve conteúdo decifrado com verificação de hash, 404 para id
  inexistente e 409 `corrupt` quando o conteúdo não confere.

Estados cobertos por teste: 401 sem token, 403 com escopo errado, 200 com escopo correto,
404 para id inexistente e 409 `results_disabled` quando o armazenamento está desligado.
