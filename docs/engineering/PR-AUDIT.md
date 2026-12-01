# Auditoria adversarial do PR #2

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
