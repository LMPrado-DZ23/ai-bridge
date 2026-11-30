# Release Candidate 1.0.0 — artefatos, instalação e rollback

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
| `release/packages/dz23aibridge-1.0.0-py3-none-any.whl` | 1 004 KB | `5cd38f00…a7d3` |
| `release/packages/dz23aibridge-1.0.0.tar.gz` | 1 056 KB | `ffe1b8b3…2eaf` |
| `release/ai-bridge-1.0.0-portable-win64.zip` | 60,8 MB | `ce071ceb…c13a` |
| `release/sbom.cdx.json` (CycloneDX 1.5) | 14 KB | 102 componentes |
| `release/SHA256SUMS.txt` | — | cobre os 4 arquivos acima |

Rebuild de 2026-11-30 17:25 no commit `d2903ae`, com tudo o que veio depois:
card "usar login existente", catálogo real de modelos (12 do Codex), modelos do
Claude lidos do binário, diagnóstico de credencial na tela de Provedores, política
de execução criável pela UI, `aria-current` em todas as telas e erro de upstream
sem recodificação. Também inclui **log de crash em arquivo** para o build de janela.

Exercitado no **binário**, não no código:

```text
dist\AI-Bridge.exe (janela)      -> sem caixa de erro; /healthz {"ok":true,"pid":36420}
duas execuções do exe            -> mesma porta 50931, mesmo pid, 2 processos (nenhum órfão)
portátil extraído do zip         -> /healthz {"ok":true,"pid":26140} e UI renderizando
ai-bridge-cli.exe doctor         -> exit 0
ai-bridge-cli.exe agents list    -> exit 0
ai-bridge-cli.exe jobs list      -> exit 0
ai-bridge-cli.exe workspaces list-> exit 0
ai-bridge-cli.exe handoff export -> exit 0 (1 355 bytes de diff, sha256 976478b8)
ai-bridge-cli.exe mcp serve      -> responde initialize (JSON-RPC) e tools/list com 8 ferramentas
```

Antes desse rebuild o executável de janela **abria uma caixa "Error"** e morria:
com `console=False`, `sys.stdout` é `None` e o `print()` do modo navegador estourava.

Conteúdo do portátil: `AI-Bridge.exe`, `ai-bridge-cli.exe`, `README.md`,
`LICENSE`, `CHANGELOG.md`, `COMO-USAR.txt`.

## Matriz de sistemas operacionais

| Sistema | Artefato | Estado | Evidência |
|---|---|---|---|
| **Windows 11 x64** | portátil (zip) | **VALIDADO** | extraído em pasta limpa; `ai-bridge-cli.exe doctor --json` → **exit 0** |
| Windows x64 | instalador NSIS | **BLOQUEADO** | `makensis` ausente; download portátil do SourceForge devolveu HTML (0,1 MB), não o arquivo |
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
| `makensis` ausente | sem instalador NSIS; portátil existe | `winget install NSIS.NSIS` |
| Sem runner Linux/macOS | app desktop não executado nesses SOs | rodar em host real (a CI cobre só o pacote) |
| Publicação | nada no PyPI (404 confirmado) | autorização explícita do proprietário |
| Homologação ao vivo de agente | execução não exercitada com agente real neste host | ambiente com `%TEMP%`/home graváveis |
