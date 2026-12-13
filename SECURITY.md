# Política de segurança — AI Bridge

## Escopo

O AI Bridge roda um proxy HTTP **exclusivamente em loopback** (`127.0.0.1`) e
grava credenciais no keyring do sistema operacional. Esta política cobre o
aplicativo, o proxy, a interface desktop e os módulos de integração.

## Como reportar uma vulnerabilidade

Não abra issue pública para falhas de segurança. Use
[Security Advisories](https://github.com/LMPrado-DZ23/ai-bridge/security/advisories/new)
no GitHub. Inclua: versão/commit, sistema operacional, passos de reprodução sem
credenciais reais, impacto esperado e, se possível, o teste que deveria cobrir
o caso.

Prazo de resposta alvo: reconhecimento em 5 dias úteis; correção ou mitigação
documentada em até 30 dias para falhas de severidade alta.

## O que já está garantido (com teste)

| Controle | Onde | Verificação |
|---|---|---|
| Credenciais fora do arquivo de config | `config.py` (keyring) | `tests/test_security.py`, `tests/test_bridge.py` |
| Proxy só em loopback + validação de `Host` | `proxy.py` | `tests/test_security.py` |
| Erros do provedor sem vazar a chave na UI | `bridge.py` (`test_provider`: `[chave ocultada]`) | `tests/test_bridge.py` |
| OAuth: `state` de uso único, callback em loopback, TTL | `oauth_login.py` | `tests/test_oauth.py`, `tests/test_bridge_oauth.py` |
| Destinos sem TLS | `oauth.py` | HTTP só é aceito em loopback; destinos remotos exigem HTTPS |
| Replay e configuração de rate limit | `proxy_auth.py` | nonce isolado por token; valor inválido usa limite seguro padrão |
| Abertura de URL com allowlist (esquema + host + path, sem `userinfo`) | `bridge.py` (`_is_allowed_browser_url`) | `tests/test_url_guard.py` |
| Saída de agente é dado, nunca markup | `ui/app.js` (`escHtml`) | `tests/test_ui_agents.py` + teste em DOM real |
| Saída de agente limitada e árvore de processos encerrada de fato | `agents.py` | `tests/test_f1_hardening.py` |
| Jobs: cancelamento confirmado, recuperação após crash, WAL | `agent_jobs.py` | `tests/test_f1_hardening.py` |
| Contraste WCAG AA dos tokens de texto | `ui/app.css` | `tests/test_ui_tokens.py` |
| Auditoria de dependências | venv inteiro contra o OSV | `docs/engineering/SECURITY_AUDIT.md` |

## Limites conhecidos e honestos

- **Worktree não é sandbox.** O runner experimental isola edições, não leitura
  de arquivos nem rede. A execução está desativada na interface e o binário
  publicado não contém o runner.
- **`localhost` não é um controle de segurança por si só.** O proxy valida
  `Host` e não aceita nomes de máquina, e exige um token próprio do AI Bridge
  em cada rota protegida. O token tem escopo, expiração, revogação, rate limit e
  proteção contra replay; `/health` e o callback OAuth são as exceções abertas.
  A implementação e os testes estão em `ai_bridge/proxy_auth.py` e
  `tests/test_proxy_auth.py`.
- **Wrappers `.cmd/.bat/.ps1` são recusados**, não executados: a descoberta os
  marca como `wrapper_rejected`.
- **Prompt ainda trafega em `argv`** no runner experimental (limitação
  registrada; correção por adaptador prevista para F2).

## Versões suportadas

Apenas a última release e o HEAD da branch de desenvolvimento recebem correções.
O projeto não publica LTS.

## Divulgação

Correções de segurança são publicadas com nota no `CHANGELOG.md`. Não há
programa de recompensa.
