# Auditoria adversarial do PR #3

## Encerramento corrente — 2026-12-13 — HEAD da branch (`current-head: branch-tip`)

Esta seção é a revisão corrente do PR [#3](https://github.com/LMPrado-DZ23/ai-bridge/pull/3).
Os blocos abaixo são históricos e preservados para rastreabilidade; não substituem a
revisão deste HEAD.

| Área | Resultado | Evidência corrente |
|---|---|---|
| Diff completo main → branch | **PASS sem P0/P1 identificado** | `git diff --stat main...HEAD` e inspeção dirigida de autenticação, SSE, execução, instalador e migrações |
| Segredos | **PASS** | ocorrências detectadas são fixtures sintéticas em testes (`PROBE-TOKEN`, `sk-nao-deve-aparecer`); nenhuma credencial real no diff |
| Execução de agentes | **PASS mecânico / BLOCKED externo** | política fail-closed, argv/stdin e subprocessos cobertos; execução live depende de home/sessão autorizada |
| SSE e protocolos | **PASS** | contratos e testes de streaming em `tests/test_proxy_streaming_contract.py`, `tests/test_codex_responses.py` e `tests/test_proxy.py` |
| Instalador/migração | **PASS local** | NSIS, instalação, CLI, desinstalação e preservação de configuração verificados no candidato |
| CI | **PASS quando associado ao HEAD** | consultar `gh run list --branch codex/bridge-goal-continuity-v4` e filtrar pelo `headSha` corrente |
| Decisão | **ENGINEERING_COMPLETE** | homologação live, máquina externa e publicação continuam pendentes |

Não foi encontrado defeito P0/P1 reproduzível que justifique alteração de código neste
encerramento. Não iniciar novo ciclo sem defeito reproduzível.

## Classificação corrente — 2026-12-12

O comando `.\\.venv\\Scripts\\python.exe scripts\\pr_audit.py --json` foi repetido
no HEAD da branch e terminou com exit 0. O campo `ok` do script é estruturalmente
`true`; `secrets.ok=false` e `tests.ok=false` são sinais para revisão, não prova de
segredo real ou de relaxamento de teste.

Os achados correntes foram classificados assim:

- padrões `sk-ant-*`, `sk-*`, `ghp_*`, `AKIA*` e PEM aparecem somente em fixtures e
  asserts de redação/segurança; são marcadores sintéticos, não credenciais de uso;
- os dois asserts removidos na série foram substituídos por asserções comportamentais
  mais fortes, conforme a revisão histórica abaixo;
- os skips novos são guardas explícitos de plataforma, disponibilidade de `git` ou
  privilégio de symlink/junction, e os skips observados no Windows estão inventariados
  em `SKIPPED_TESTS.md`;
- `forbidden_files=[]`, `test_functions_removed=[]`, `merge_commits=[]`, árvore limpa e
  nenhuma tag no HEAD foram confirmados na execução corrente.

EVIDENCE: `scripts/pr_audit.py --json` → exit 0; revisão manual dos 16 padrões
sintéticos e dos skips condicionais; nenhum segredo real ou arquivo de credencial.

- **Data:** 2026-12-01
- **HEAD auditado:** `ae0fbc1` (base `main`)
- **Comando:** `.\\.venv\\Scripts\\python.exe scripts\\pr_audit.py` (ou `--json`)
- **Natureza:** leitura de git, sem alterar nada. A ferramenta **aponta**, não aprova.

## Números do diff

| Métrica | Valor |
|---|---|
| commits em `main...HEAD` | 171 |
| arquivos tocados | 164 |
| linhas | +28 444 / −252 |
| merge commits | 0 |
| tag apontando para o HEAD | nenhuma |

## Varredura de segredo (linhas adicionadas)

Padrões: `sk-ant-…`, `sk-…`/`sk-proj-…`, `ghp_…`/`gho_…`, `AIza…`, `AKIA…`, chave privada
PEM, `xox…`. Também sinaliza arquivos que nunca devem entrar versionados (`.env`,
`auth.json`, `credentials.json`, `id_rsa`, `proxy-token.txt`).

**Resultado: 0 achado, 0 arquivo proibido.** Nenhum token, chave ou nome de arquivo de
credencial aparece nas linhas adicionadas.

## Testes: a pergunta certa é "alguém afrouxou?"

| Item | Quantidade | Avaliação |
|---|---|---|
| funções de teste removidas | **0** | — |
| asserts removidos | 2 | ambos **substituídos por asserção mais forte** (abaixo) |
| skips novos | 14 | todos guardas de plataforma ou de capacidade do host |

### Os 2 asserts, um por um

1. `tests/test_claude_desktop_detection.py` — era
   `assert entry["inferenceGatewayApiKey"] == "ai-bridge-local"`. Substituído por:
   a chave começa com `ab_`, **autentica no proxy** e a entrada tem `aiBridgeManaged`.
   A asserção antiga verificava uma constante; a nova verifica comportamento (R1).
2. `tests/test_translate.py` — era `assert result['content'][0]['input'] == {}`
   (argumentos de ferramenta quebrados viravam vazio). Substituído por
   `{'': 'NOT JSON'}`: o texto quebrado é **preservado** para o erro aparecer em vez de
   chamar a ferramenta sem argumento (correção C20).

Nenhum dos dois esconde comportamento: os dois passaram a exigir **mais**.

### Os 14 skips

- `skipif(sys.platform != 'win32')` (5): `cmd.exe`, `taskkill`, diferença de caixa —
  não existe POSIX equivalente a testar no Windows e vice-versa.
- `skipif(shutil.which('git') is None)` (4): o teste precisa de git no PATH; sem ele o
  teste não mede nada e falharia por ambiente, não por código.
- `skip('comportamento específico de POSIX')` e `skip('permissão POSIX…')` (3): os dois
  skips documentados em `SKIPPED_TESTS.md`.
- `skip('sem privilégio para symlink/junction…')` (2): o host não permite criar o link;
  o teste continua sendo executado onde o privilégio existe.

Todos são "não dá para medir aqui", não "não quis medir". `SKIPPED_TESTS.md` lista os que
aparecem no Windows local.

## Publicação

- Nenhuma tag no HEAD, nenhuma tag movida.
- Release `latest` existente é de **2026-10-28**, anterior a esta série, e a tag continua
  em `86f7895` (verificado em `release_check.py`).
- Nenhum PyPI publish, nenhum GitHub Release criado nesta série.

## O que esta auditoria **não** prova

- Segredo fora dos padrões (uma senha em prosa, por exemplo) não é pego por regex.
- Não substitui revisão humana de arquitetura e de produto.
- Não mede execução real de agente, janela nativa, instalador ou desktop Linux/macOS —
  isso está em `PRODUCT_COMPLETION.md` como `NOT_RUN`/`BLOCKED_BY_EXTERNAL`.


## Revisão independente (2026-12-01, HEAD `c3a9ba7`)

Um revisor independente leu `main...HEAD` sem alterar nada. **Nenhum bloqueador.** Dez
achados obrigatórios e cinco observações. Correções já aplicadas nesta rodada:

| Achado | Correção |
|---|---|
| `ci_green` aceitava CI de **outro** commit (branch fixo, `headSha` ignorado) | `gh run list --commit <head>`, aceita só execução do HEAD medido; ausência ou run em andamento = `NOT_RUN` |
| `ready_to_publish` era `False` literal | derivado dos itens; o motivo lista cada impedimento pelo nome |
| Teste tautológico `rc.main(['--ci']) in (0, 1)` | agora `== 1`; passa a reprovar de verdade |
| Retenção de resultados não valia na leitura | `read()` trata `expires_at` vencido como `NotFound('expired')` e apaga a linha |
| `OSError` ao ler a chave AES-GCM gerava chave nova (perda do histórico) | só `FileNotFoundError` cria; outro `OSError` e tamanho inválido falham sem sobrescrever; criação com `O_EXCL` |
| `_touch()` reescrevia o cofre e rodava `icacls` em cada request, dentro do lock | throttle de 60 s por token e ACL só quando o arquivo é criado/rotacionado |
| Revogar todos os tokens fazia o próximo start semear `default` com todos os escopos | `enforced()` considera qualquer registro; lockdown não é desfeito |
| Escopo `results:read` sem rota | `GET /v1/results` e `GET /v1/results/<id>` com o gate |

Pendentes desta lista (próxima rodada): `uninstall()` com `rmtree`, comando `rescue`
apontando para `jobs status`, idempotência de job na corrida, `agents.delegate()` morto,
contradição na primeira linha de `PRODUCT_COMPLETION.md`, semântica da flag `redacted` e
docstring de auditoria sem sink.
