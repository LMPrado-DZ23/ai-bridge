# Release Candidate 1.0.0 — artefatos, instalação e rollback

> **Snapshot histórico (2026-12-06):** o branch `codex/professional-v2` tinha o
> HEAD verificável por `git rev-parse HEAD` e CI verde no run associado ao HEAD,
> suíte integral com 1353 passed/2 skipped e cobertura de linhas total de 84,1%.
> <!-- current-head: branch-tip; current-ci: workflow -->
> Este documento contém snapshots históricos; não confundir o SHA histórico abaixo
> com a proveniência da verificação corrente. O veredito permanece
> **NOT_RELEASE_READY**: o instalador e o smoke nativo local passaram, mas ainda faltam fluxo live autorizado no cliente, matriz Windows completa, assinatura e evidência visual de UX.

## Verificação corrente — encerramento do PR #3 — 2026-12-13 — HEAD da branch (`current-head: branch-tip`)

O candidato corrente foi reconstruído no diretório padrão `release/`, sem publicação.
O `release_check.py` marcou `PASS=13` e `FAIL=0`; com `--with-tests`, a suíte registrou
**1414 passed, 2 skipped, 0 failed**. O CI do HEAD deve ser confirmado pelos runs de
push e pull request cujo `headSha` seja exatamente o resultado de `git rev-parse HEAD`;
runs de outros commits não contam.

| Artefato | Estado | Evidência |
|---|---|---|
| `release/AI-Bridge-Setup.exe` | **PASS** | NSIS; instalação silenciosa, GUI/CLI, `--help` e desinstalação verificados |
| `release/ai-bridge-1.0.0-portable-win64.zip` | **PASS** | portable smoke no binário extraído |
| `release/packages/*` | **PASS** | wheel e sdist construídos e validados |
| `release/sbom.cdx.json` | **PASS** | CycloneDX 1.5, 192 componentes |
| `release/SHA256SUMS.txt` | **PASS** | hashes conferidos pelo release check |

O veredito operacional é **ENGINEERING_COMPLETE**. Live Claude/API, DPI real,
assinatura, SmartScreen, máquina limpa externa e publicação continuam
`BLOCKED_BY_EXTERNAL_DEPENDENCY` ou `NOT_RUN`; portanto este documento não declara
`WINDOWS_BETA_READY` nem `RELEASE_READY`.

## Snapshot de homologação local — 2026-12-12 — HEAD da branch

Esta rodada substituiu o empacotamento one-file por **onedir** para manter Python.NET,
WebView2 e seus DLLs em caminhos reais. Evidências reproduzidas no Windows 11 x64:

```text
pytest tests -q                         -> 1404 passed, 2 skipped
ruff check --select E4,E7,E9,F ...      -> All checks passed
CLI instalado doctor --json             -> exit 0; native_window_ready=True; pythonnet.loads=True
Instalador NSIS                        -> exit 0; GUI/CLI/_internal presentes; SHA conferido
Janela instalada                       -> título AI Bridge; respondendo; UI carregada
Desinstalação silenciosa               -> exit 0; reinstalação posterior validada
Portátil extraído doctor --json         -> exit 0; native_window_ready=True
SBOM                                    -> CycloneDX 1.5; 95 componentes
```

O instalador e o portátil foram construídos localmente; não houve publicação de release,
tag ou merge na `main`. Assinatura, SmartScreen e homologação em máquina limpa externa
continuam `BLOCKED_BY_EXTERNAL_DEPENDENCY`; upgrade e rollback do instalador foram
verificados no ambiente descartável `.codex-run/installer-cycle-2026-12-12/upgrade-rollback.json`.
Isso não substitui uma máquina limpa externa nem a validação de assinatura/SmartScreen.

Gerado em 2026-11-30 a partir de `feat/agent-orchestration`. **Nada foi publicado**:
sem tag estável, sem GitHub Release, sem PyPI.

## Artefatos construídos

Comando reproduzível:

```powershell
pyinstaller build.spec          # AI-Bridge.exe        (GUI)
pyinstaller build_cli.spec      # ai-bridge-cli.exe    (console)
.\.venv\Scripts\python.exe scripts\build_release_candidate.py --out release
```

| Artefato | Tamanho | SHA-256 |
|---|---|---|
| `release/packages/dz23aibridge-1.0.0-py3-none-any.whl` | 1 035 KB | `c2d5f025…7966` |
| `release/packages/dz23aibridge-1.0.0.tar.gz` | 1 166 KB | `2d2dc529…52dc` |
| `release/ai-bridge-1.0.0-portable-win64.zip` | 61,0 MB | `4ead1b4e…aed` |
| `release/sbom.cdx.json` (CycloneDX 1.5) | 14 KB | 102 componentes |
| `release/SHA256SUMS.txt` | — | cobre os 4 arquivos acima |

Rebuild de 2026-12-01 13:50 no commit `e13f847`, com os três defeitos desta rodada
fechados (callback OAuth sempre em loopback, cookie removido junto do provedor,
`config import --force` substituindo e sem gravar `api_key`) e a correção de UI que
impede o boot de desfazer a navegação do usuário.

Exercitado no **binário**, não no código:

```text
portátil extraído do zip (SHA e13f847)
  COMO-USAR.txt                         -> inclui AUTENTICACAO, RESULTADOS, JANELA NATIVA, AINDA NAO PROVADO
  ai-bridge-cli.exe plugin build        -> 11 comandos
  ai-bridge-cli.exe plugin validate     -> PASS (validador do host)
  ai-bridge-cli.exe sessions kinds      -> codex: supervisor, handoff, rerun; nativa: não
  ai-bridge-cli.exe doctor              -> segredos: restritos ao dono (ACL)
  ai-bridge-cli.exe doctor --quiet      -> exit 0, sem saída (usado pelo hook SessionStart)
  ai-bridge-cli.exe jobs submit         -> existe; sem política sai 4 com motivo (usado pelo delegate)
  ai-bridge-cli.exe agents matrix       -> 26 CLIs no catálogo, 23 com comando oficial de instalar
  ai-bridge-cli.exe doctor              -> agentes descobertos: 10/19
                                           desktop: janela nativa indisponível — pythonnet não carrega o runtime .NET
  ai-bridge-cli.exe agents matrix       -> total=19 instalados=11 com_launch=8 com_adaptador=6
  ai-bridge-cli.exe jobs list --json    -> exit 0, {"count":0,"execution_enabled":true}
  ai-bridge-cli.exe auth status         -> exigida: não (nenhum token ativo) + caminho do cofre
  ai-bridge-cli.exe mcp serve           -> exit 0, initialize respondido
                                           {"serverInfo":{"name":"ai-bridge","version":"1.0.0"}},
                                           stdout só protocolo
conteúdo do zip: AI-Bridge.exe, ai-bridge-cli.exe, README.md, LICENSE, CHANGELOG.md, COMO-USAR.txt
```

O `.exe` de janela **nesta máquina** cai para o modo navegador (pywebview não sobe) e
grava o motivo em `~/.ai-bridge/crash.log` quando falha antes de abrir. Bandeja e janela
nativa **não** são declaradas testadas: o processo não passou por elas.

Antes desse rebuild o executável de janela **abria uma caixa "Error"** e morria:
com `console=False`, `sys.stdout` é `None` e o `print()` do modo navegador estourava.

Conteúdo do portátil: `AI-Bridge.exe`, `ai-bridge-cli.exe`, `README.md`,
`LICENSE`, `CHANGELOG.md`, `COMO-USAR.txt`.

## Matriz de sistemas operacionais

| Sistema | Artefato | Estado | Evidência |
|---|---|---|---|
| **Windows 11 x64** | portátil (zip) | **VALIDADO** | extraído em pasta limpa; `ai-bridge-cli.exe doctor --json` → **exit 0** |
| Windows x64 | instalador NSIS | **PARCIALMENTE VALIDADO** | `makensis` gerou o instalador, que foi instalado/desinstalado silenciosamente e teve a CLI executada; assinatura, SmartScreen e matriz Win10/Win11 ainda não testadas |
| **Windows x64** | wheel | **VALIDADO** | instalado em venv limpo; upgrade 0.9.0 → 1.0.0 com config preservada |
| Linux | wheel/sdist | **PARCIAL** | wheel é `py3-none-any`; testes e `ruff` verdes no CI (ubuntu 3.10/3.12); **app desktop não testado** (pywebview/GTK) |
| macOS | wheel/sdist | **PARCIAL** | idem; testes verdes no CI (macos 3.10/3.12); **app desktop não testado** |

Nenhum SO é declarado homologado sem execução real: **só Windows x64 tem app e
CLI executados**. Linux e macOS têm apenas o pacote Python verificado em CI.

## Instalação — Windows (portátil, sem instalador)

```powershell
Expand-Archive ai-bridge-1.0.0-portable-win64.zip -DestinationPath C:\AI-Bridge
C:\AI-Bridge\ai-bridge-1.0.0-portable-win64\AI-Bridge.exe
C:\AI-Bridge\ai-bridge-1.0.0-portable-win64\ai-bridge-cli.exe doctor --json
```

Nada é escrito na pasta: configuração e banco ficam em `%USERPROFILE%\.ai-bridge`.

## Instalação — via PyPI (quando publicado)

```powershell
pip install dz23aibridge            # CLI + pacote
pip install "dz23aibridge[mcp]"     # + servidor MCP
ai-bridge doctor --json
```

## Atualização

```powershell
# portátil: substituir a pasta (a configuração está fora dela)
Expand-Archive ai-bridge-<nova>-portable-win64.zip -DestinationPath C:\AI-Bridge -Force

# pacote
pip install --upgrade dz23aibridge
```

**Teste executado** (sintético, porque não existe versão publicada anterior):
instalei um wheel `0.9.0` construído do próprio código com a versão alterada,
gravei um `config.json` com um provedor, instalei `1.0.0` por cima:

```
versao apos instalar 0.9.0: 0.9.0
versao apos upgrade:      1.0.0
config preservada:        True
doctor exit=0
```

## Desinstalação

| O quê | Como | O que permanece |
|---|---|---|
| portátil | apagar a pasta | `%USERPROFILE%\.ai-bridge` (config, jobs, handoffs, backups) |
| pacote | `pip uninstall dz23aibridge` | idem |
| integração Claude Desktop | `disconnect` na tela do destino **antes** de desinstalar | restaura `deploymentMode` e `appliedId` originais |
| integração Codex | idem | restaura `model_provider`/`model` e o catálogo |

## Rollback

1. **Portátil**: mantenha a pasta anterior renomeada (`AI-Bridge-1.0.0`) e volte a
   apontar o atalho para ela. A configuração é compartilhada e compatível.
2. **Pacote**: `pip install dz23aibridge==<versão anterior>`.
3. **Claude Desktop / Codex**: se a integração ficou inconsistente, desconecte na
   tela do destino — o AI Bridge guarda o snapshot original e o restaura. Os
   backups também estão em `~/.ai-bridge/backups/`.
4. **Pior caso**: `%USERPROFILE%\.ai-bridge\config.json` é JSON legível; copie o
   backup antes de qualquer atualização.

## Preservação de configuração

| Item | Local | Sobrevive a |
|---|---|---|
| provedores, destinos, preferências | `~/.ai-bridge/config.json` | upgrade, reinstalação, desinstalação |
| credenciais | keyring do SO (DPAPI/Keychain/libsecret) | idem |
| jobs e histórico | `~/.ai-bridge/jobs.db` (SQLite) | idem |
| handoffs exportados | `~/.ai-bridge/handoffs/` | idem |

## Bloqueios externos

| Bloqueio | Efeito | Como destravar |
|---|---|---|
| Fluxo live de cliente | Claude atingiu limite semanal; Codex bloqueou execução MCP por política/contexto | repetir com cota e aprovação disponíveis |
| Matriz do instalador | smoke local passou; Win10/Win11, assinatura e SmartScreen não foram exercitados | executar em máquinas limpas correspondentes |
| Sem runner Linux/macOS | app desktop não executado nesses SOs | rodar em host real (a CI cobre só o pacote) |
| Publicação | nada no PyPI (404 confirmado) | autorização explícita do proprietário |
| Homologação ao vivo de agente | execução não exercitada com agente real neste host | ambiente com `%TEMP%`/home graváveis |


## Atualização, desinstalação e preservação de configuração (medido 2026-12-01)

Feito em **venv descartável** (`pip install --no-index --no-deps`), sem tocar na instalação
do proprietário:

```text
1. venv novo + wheel 1.0.0 instalado            -> versão 1.0.0
2. config.json criado (1 provedor + results on) -> sha256 5AA91D1C7D81C95D
3. pip install --force-reinstall (atualização)  -> versão 1.0.0
4. config depois da atualização                 -> sha256 5AA91D1C7D81C95D  (preservado)
5. pip uninstall -y dz23aibridge                -> Successfully uninstalled
6. config depois da desinstalação               -> sha256 5AA91D1C7D81C95D  (preservado)
7. versão fora do repositório                   -> PackageNotFoundError (removido)
```

**Uma armadilha registrada:** rodar `importlib.metadata.version` de dentro do repositório
dá falso positivo, porque o `dz23aibridge.egg-info` do diretório entra no `sys.path` — a
verificação tem de ser feita fora da árvore do repositório.

## Ciclo completo de versões, incluindo rollback (medido 2026-12-01)

Artefato anterior construído **descartável** para exercitar downgrade: cópia do pacote com
`APP_VERSION = '0.9.0'`, wheel em pasta temporária (não entra no release).

```powershell
# 1) artefato 0.9.0 descartável
pip wheel . --no-deps --no-build-isolation --wheel-dir .tmpdir/wheels090
# 2) ciclo no venv descartável (config.json com sha256 5AA91D1C7D81C95D)
pip install --no-index --no-deps --force-reinstall dz23aibridge-0.9.0-...whl   -> 0.9.0
pip install --no-index --no-deps --force-reinstall dz23aibridge-1.0.0-...whl   -> 1.0.0  config preservado
pip install --no-index --no-deps --force-reinstall dz23aibridge-0.9.0-...whl   -> 0.9.0  config preservado  (ROLLBACK)
pip install --no-index --no-deps --force-reinstall dz23aibridge-1.0.0-...whl   -> 1.0.0  config preservado
```

Resultado: as quatro transições mantiveram `config.json` byte a byte igual (mesmo sha256) e
a versão reportada mudou como esperado. Desinstalação também preserva o config (medido
acima). O que continua **não** medido é rollback a partir de um canal público — não existe
canal publicado, por decisão do proprietário.

## Rascunho no GitHub (não público)

Existe um **release em rascunho** com os quatro artefatos e o `SHA256SUMS.txt` anexados:

```
tag pretendida: v1.0.0-rc.1 (a tag NÃO existe no repositório enquanto for rascunho)
alvo: commit 0706093
estado: draft — 404 para quem não tem permissão, 0 downloads
```

Nada foi publicado: sem tag pública, sem PyPI, `main` intacta. Publicar é decisão do
proprietário; o checklist passa a distinguir `rascunho (não público)` de
`publicado nesta sessão` para não confundir os dois.
