# ADR-0001 — Autenticação do proxy local (R1)

- **Data:** 2026-11-30
- **Estado:** aceita
- **Fase:** R1 de `PRODUCT_COMPLETION.md`
- **Contexto de segurança:** o proxy escuta em `127.0.0.1`. Loopback **não** é
  autorização: qualquer processo da mesma máquina — e qualquer página aberta no
  navegador, via DNS rebinding — alcança a porta local. Antes deste ADR, quem
  conseguisse abrir um socket local usava as credenciais dos provedores do usuário.

## Decisão

1. **Token por cliente**, não um segredo único compartilhado. Cada integração
   (Claude Code, Claude Desktop, Codex, automações) recebe token próprio, com nome,
   escopos (`inference`, `models:read`, `admin`), validade opcional e revogação
   independente.
2. **O disco guarda hash, nunca o segredo.** `sha256(salt + token)` com salt por
   token, em `~/.ai-bridge/proxy-tokens.json` (0600, escrita atômica). O token em
   claro aparece **uma vez**, na criação, e é gravado em arquivo 0600 só no
   bootstrap de instalação nova.
3. **Comparação em tempo constante** (`hmac.compare_digest`) contra todos os tokens.
4. **Três formatos de cabeçalho**, porque é o que os clientes já sabem mandar:
   `x-api-key` (Claude Code), `Authorization: Bearer` (clientes OpenAI/Codex) e
   `X-Bridge-Token` (UI e integrações). Nenhum cliente oficial precisa de bypass.
5. **Gate no `before_request`**, depois das checagens existentes de `Host`
   (anti-rebinding) e `Origin` (anti-CSRF). `/health` e `/oauth/callback` seguem
   abertos: o primeiro é sonda sem dados, o segundo usa `state` de uso único.
6. **Falha fechada.** Sem token ativo, o proxy **não atende**. Instalação nova recebe
   um token `default` no primeiro start, com o segredo em arquivo 0600 — não existe
   variável de ambiente nem flag que desligue a autenticação em produção.
7. **Abuso limitado por token:** 240 req/min (ajustável por
   `AI_BRIDGE_RATE_LIMIT`), resposta 429 com `Retry-After`; replay recusado por
   `X-Bridge-Nonce` dentro de 300 s.
8. **Auditoria sem segredo:** o log de eventos registra caminho, status e duração;
   o cofre registra nome/escopo/último uso. Nenhum segredo em log, argv, URL ou
   `config.json`.

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| Confiar só em loopback / PID do socket | Qualquer processo local, e páginas via rebinding, passariam |
| Um segredo único global | Sem revogação por cliente, sem escopo, sem auditoria de qual integração chamou |
| Guardar o token em claro no `config.json` | Segredo em arquivo de configuração, exatamente o que o V4 proíbe |
| Exigir mTLS | Nenhum dos clientes atuais aceita certificado de cliente sem launcher customizado |
| Bypass por variável de ambiente | Viraria o caminho usado em produção quando algo quebrasse |

## Consequências

- O usuário precisa colar o token no cliente (uma vez por integração):
  `ANTHROPIC_API_KEY` (Claude Code), `OPENAI_API_KEY` (Codex) ou o campo de chave do
  gateway do Claude Desktop. A UI e o CLI mostram o valor uma única vez.
- Rotação é operação normal: `ai-bridge auth rotate <nome>` invalida o anterior.
- Sem token ativo, `ai-bridge providers check` continua funcionando (é diagnóstico
  local), mas requisição ao proxy recebe 401.
- Testes de protocolo usam o token real da suíte; o único atalho é um harness de
  teste (`AI_BRIDGE_TEST_NO_AUTH=1`) que existe **apenas** em `tests/conftest.py`.

## Verificação

`tests/test_proxy_auth.py` (18 testes): sem credencial, inválida, revogada, expirada,
escopo insuficiente, válida, isolamento entre clientes, rate limit → 429, replay,
`/health` aberto, Origin de navegador recusado, cofre sem segredo, rotação.
Revertendo `proxy.py`, 8 desses testes falham — o gate é o que os sustenta.


## Correção de premissa: `chmod 0600` não restringe no Windows (2026-12-01)

Este ADR afirmava que o cofre fica em arquivo `0600`. Medido: no Windows `os.chmod` só
alterna o atributo "somente leitura" — um arquivo criado com `os.open(..., 0o600)` continua
legível por `BUILTIN\Usuários` e por grupos de sandbox (a ACL herdada permanece).

Por isso existe `ai_bridge/fs_security.py`:

* POSIX: `chmod 0600`;
* Windows: `icacls <arquivo> /inheritance:r /grant:r "<DONO>:F"` — remove a herança e deixa
  apenas o dono (o rótulo obrigatório não é permissão de leitura);
* `owner_only()` **verifica** depois, contando as entradas de ACL.

Aplicado ao cofre de tokens, ao segredo de cada cliente, à chave de criptografia e ao banco
de resultados. O `doctor` mostra a postura de cada arquivo (`secrets`), com motivo quando
não está restrito. Se a restrição falhar, o segredo **é apagado** e a operação falha com motivo —
é preferível não ter o segredo no disco a tê-lo legível por qualquer usuário.
