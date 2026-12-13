# TROUBLESHOOTING — rodar do código-fonte

Sintomas reais encontrados ao rodar este projeto **do fonte** (não do `.exe`),
com causa e contorno. Nenhum deles é bug do AI Bridge.

## 1. `pip install` trava sem saída

**Sintoma**: `python -m pip install -r requirements.txt` fica minutos sem
imprimir nada e não instala nada.

**Causa**: o self-check de versão do pip baixa `/simple/pip/` (centenas de
links) e, no Windows, a auto-substituição do pip pode travar.

**Contorno**:

```powershell
$env:PIP_DISABLE_PIP_VERSION_CHECK="1"
python -m pip install -r requirements.txt
```

Ou use `uv` (muito mais rápido): `uv pip install --python .venv\Scripts\python.exe -r requirements.txt`.

## 2. Escritas em `%TEMP%` / `%LOCALAPPDATA%` travam ou dão acesso negado

**Sintoma**: `tempfile.gettempdir()` devolve o diretório atual em vez de
`C:\Users\...\AppData\Local\Temp`; `pytest` cria `pytest-of-<user>` na raiz do
repositório; `pip-audit` falha com `PermissionError: [WinError 5] ... pip-audit`.

**Causa**: o processo Python não consegue criar/abrir arquivos nesses diretórios
(antivírus, política de pasta ou redirecionamento). `tempfile` então cai para o
diretório de trabalho; `platformdirs` tenta `%LOCALAPPDATA%` e falha.

**Contorno**: aponte o temporário para dentro do workspace (já ignorado no git):

```powershell
New-Item -ItemType Directory -Force .tmpdir | Out-Null
$env:TEMP=(Resolve-Path .tmpdir).Path; $env:TMP=$env:TEMP; $env:TMPDIR=$env:TEMP
```

## 3. `pywebview` não abre janela: `Failed to resolve Python.Runtime.Loader.Initialize`

**Sintoma**: `python entry.py` (ou `scripts/desktop_smoke.py`,
`scripts/agents_screen_e2e.py`) falha ao iniciar:

```
RuntimeError: Failed to resolve Python.Runtime.Loader.Initialize from
...\site-packages\pythonnet\runtime\Python.Runtime.dll
```

**Causa**: o host .NET Framework do `clr-loader` não carrega o assembly do
`pythonnet`. Verificado nesta máquina: o assembly é válido
(`Python.Runtime 3.0.5.0` / `3.2.1`), `import webview` funciona, e a falha ocorre
em `webview.start()`. Testado com `pythonnet 3.0.5` e `3.2.1` (mesmo erro) e com
`PYTHONNET_RUNTIME=coreclr` (`dotnet` não está instalado).

**Contornos**:

1. Usar o binário publicado (`AI-Bridge.exe`), que empacota o runtime de outra forma.
2. Instalar o .NET Desktop Runtime e repetir com `PYTHONNET_RUNTIME=coreclr`
   (instalação global — decisão do usuário, não do agente).
3. Validar a UI sem pywebview: `python -m pytest tests -q` cobre o contrato da
   tela e dos módulos; a renderização já foi verificada em Chromium com o
   `index.html` real e o payload real do backend.

**O que continua não verificado sem esse passo**: abrir a janela nativa, bandeja
do sistema, redimensionamento por bordas e o ciclo de vida real do app.

## 4. `python -m pytest` não encontra o pacote

Rode a partir da raiz do repositório (`ai-bridge-main/`). Se o `pytest` estiver
fora do venv, use `PYTHONPATH` apontando para `site-packages`:

```powershell
$env:PYTHONPATH=(Resolve-Path .\.venv\Lib\site-packages).Path
python -m pytest tests -q
```

## 5. Binário one-file falha com `Could not create temporary directory!`

O `AI-Bridge.exe` e o `ai-bridge-cli.exe` são PyInstaller **one-file**: eles se
extraem para `%TEMP%` antes de rodar. Se o `%TEMP%` do usuário não for gravável
(política de grupo, perfil de serviço, disco cheio), o processo morre antes do
Python iniciar:

```
[PYI-1234:ERROR] Could not create temporary directory!
```

Solução: aponte o temp para um diretório gravável na chamada.

```powershell
$env:TEMP = 'C:\temp\ai-bridge'; $env:TMP = $env:TEMP
.\ai-bridge-cli.exe doctor --json
```

Foi exatamente o que aconteceu nesta máquina de desenvolvimento, onde o `%TEMP%`
é bloqueado por ACL — o binário está correto, o ambiente não.

## 6. Agente descoberto mas falha com `permission` ao executar

Codex grava em `~/.codex`; quando esse diretório (ou o `%TEMP%` que ele usa) está
bloqueado para o processo, a execução falha e a tela Tarefas mostra o rótulo
`permission` — nunca a saída bruta. Verifique a ACL do diretório e do perfil:

```powershell
icacls "$env:USERPROFILE\.codex"
```

O mesmo vale para `claude` (`~/.claude`). Isso não é bug do AI Bridge: a
descoberta (`--version`) consegue rodar, a execução completa não.

## 7. `ai-bridge` não é reconhecido no terminal

Duas instalações diferentes, dois caminhos:

- pacote: `pip install dz23aibridge` cria o console script `ai-bridge`;
- instalador: além do `AI-Bridge.exe` (GUI), instala o `ai-bridge-cli.exe` — use o
  nome completo ou adicione a pasta à `PATH`.

Confira qual está em uso:

```powershell
Get-Command ai-bridge, ai-bridge-cli -ErrorAction SilentlyContinue | Select-Object Name, Source
```

## 8. A janela não abre: `Failed to resolve Python.Runtime.Loader.Initialize`

`pywebview` no Windows usa `pythonnet`, que precisa de runtime .NET. Sintomas
medidos nesta máquina:

```
pythonnet 3.2.1 · .NET Framework 4.8 presente · `dotnet` ausente
netfx   -> Failed to resolve Python.Runtime.Loader.Initialize
coreclr -> Failed to create a .NET runtime (coreclr): nenhum runtime instalado
```

O AI Bridge **cai automaticamente para o modo navegador**: serve a mesma UI em
`http://127.0.0.1:<porta>/?t=<token>` e abre o navegador. Se quiser a janela
nativa, instale o **.NET Desktop Runtime** (8.0 x64) e rode de novo — o
`pythonnet` passa a resolver o assembly e o `pywebview` abre.

A bandeja (`pystray`) também pode falhar com `PermissionError [WinError 5]` em
processo com token restrito. Isso é registrado e o app segue sem bandeja.

### O que já foi tentado para recuperar a janela nativa (medido)

| Tentativa | Resultado |
|---|---|
| `.NET Desktop Runtime 8` portátil (`dotnet-install.ps1 -Channel 8.0`) | `import clr` passou a funcionar (`runtime 8.0.34`), mas o `pywebview` falhou em `clr.AddReference('System.Windows.Forms')`: `Could not load file or assembly 'System.Windows.Forms'` — o pythonnet 3.2.1 não expõe o framework `Microsoft.WindowsDesktop.App` |
| `pythonnet.load('coreclr', runtime_config=<dict>)` | `Failed to create a .NET runtime` (a API espera caminho de arquivo, não dict) |
| `runtime_config` apontando para um `runtimeconfig.json` com `Microsoft.WindowsDesktop.App` | runtime carrega, mas `System.Windows.Forms` continua ausente |
| `PySide6-Essentials` + `PySide6-Addons` 6.12 (backend Qt do pywebview) | pacote instalado (309 MB) **sem** `QtWebEngineWidgets`; QtWebEngine não vem nessa distribuição |

### O que foi tentado depois (e o erro exato de cada caminho)

| Caminho | Erro final |
|---|---|
| **.NET Framework 4.8** (padrão do `pythonnet`) | `Failed to resolve Python.Runtime.Loader.Initialize` — o `Python.Runtime.dll` do pythonnet 3.2.1 é compilado para o runtime moderno e não tem esse entry point no netfx |
| **.NET 8 + `Microsoft.WindowsDesktop.App`** (pré-carregando `System.Windows.Forms.dll`, `System.Drawing.Common.dll` e `Microsoft.Win32.SystemEvents.dll` por caminho absoluto) | `System.TypeLoadException: Could not load type 'System.Windows.Forms.ContextMenu'` — o backend `edgechromium` do `pywebview` 6.2.1 usa API de WinForms do .NET Framework, **removida** no .NET moderno |
| Qt (`PySide6-Essentials` + `-Addons` 6.12) | pacote sem `QtWebEngineWidgets`; o backend Qt do pywebview não inicia |

Conclusão medida: com **pywebview 6.2.1 + pythonnet 3.2.1**, a janela nativa não
abre nesta máquina por incompatibilidade de runtime com o backend usado — não é
configuração que falte. Alternativas viáveis no futuro: pywebview com backend que
suporte .NET moderno, ou distribuição Qt com QtWebEngine. Até lá, o **modo
navegador é o caminho suportado** e é 100% funcional (mesma UI, mesma API).

## "Could not create temporary directory!" ao abrir o .exe

Sintoma, ao rodar `AI-Bridge.exe` ou `ai-bridge-cli.exe`:

```
[PYI-xxxxx:ERROR] Could not create temporary directory!
```

O executável é *onefile*: o PyInstaller extrai o conteúdo para `%TEMP%` antes de rodar.
Se essa pasta não existir, estiver cheia ou o usuário não puder escrever nela, o app morre
antes de qualquer coisa — inclusive antes do log de crash.

Como confirmar e resolver:

```powershell
$env:TEMP                        # deve ser uma pasta existente e gravável
Test-Path $env:TEMP
Test-Path (Join-Path $env:TEMP 'teste.txt')   # se der erro, é permissão
```

Opções, em ordem:

1. liberar escrita em `%TEMP%` (o normal é `C:\Users\<você>\AppData\Local\Temp`);
2. limpar temporários antigos se o disco estiver cheio;
3. rodar apontando para outra pasta gravável:
   `set TEMP=D:\temp && set TMP=D:\temp && AI-Bridge.exe`;
4. usar o pacote portátil extraído do ZIP (mesmo comportamento) ou rodar do código-fonte.

Verificado em 2026-11-30: com `TEMP` apontando para uma pasta gravável, os dois binários
funcionam — `ai-bridge-cli.exe doctor --json` devolveu os agentes descobertos e
`providers check` devolveu credencial e URL do request.

## 401 `credencial ausente` / `credencial inválida` no proxy (R1)

Desde o R1 o proxy exige token de cliente; loopback não é autorização.

```json
{"error": {"message": "credencial ausente: envie o token do AI Bridge em ...",
           "type": "missing"}}
```

Ordem de verificação:

```powershell
ai-bridge auth status                 # existe token ativo?
type $env:USERPROFILE\.ai-bridge\proxy-token.txt   # token do primeiro start
ai-bridge auth create claude-code --scope inference  # ou crie um novo (mostra uma vez)
```

Depois ponha o token no cliente: `ANTHROPIC_API_KEY` (Claude Code), `OPENAI_API_KEY`
(Codex) ou `X-Bridge-Token` (UI/MCP). Se a resposta for `403 insufficient_scope`, o
token existe mas não tem o escopo da rota (`inference` para `/v1/messages`, `/v1/responses`,
`/v1/chat/completions`; `models:read` para `/v1/models`). Se for `429`, o rate limit por
token (240/min) foi atingido — `AI_BRIDGE_RATE_LIMIT` ajusta.

## A janela nativa não abre (pywebview) — causa raiz medida

Sintoma: o processo sobe, cai para o modo navegador e o log mostra

```text
WARNING:ai_bridge:janela nativa indisponível (RuntimeError: Failed to resolve
Python.Runtime.Loader.Initialize from ...\pythonnet\runtime\Python.Runtime.dll)
```

Diagnóstico (`ai-bridge doctor`, campo `desktop`):

```powershell
ai-bridge doctor --json | Select-String -Pattern "desktop|reasons|actions"
```

Causa medida neste host (2026-12-01): `pywebview 6.2.1` no Windows usa o backend
EdgeChromium, que exige **pythonnet + runtime .NET**. `pythonnet 3.2.1` não encontra
runtime: o caminho `netfx` falha em `Python.Runtime.Loader.Initialize` e forçar
`PYTHONNET_RUNTIME=coreclr` falha antes, com `Failed to create a .NET runtime (coreclr)`;
`dotnet` não existe no PATH.

Correção (exige instalação, portanto não é feita pelo app):

```powershell
winget install Microsoft.DotNet.DesktopRuntime.8
winget install Microsoft.EdgeWebView2Runtime
```

Depois disso, reabrir o app. `ai-bridge doctor` passa a mostrar
`desktop: pré-requisitos ok (não testada)` — a sonda **não** abre janela, então presença de
pré-requisito nunca é tratada como homologação da janela nativa.

## `doctor` diz "ATENÇÃO — há segredo sem restrição"

`ai-bridge doctor` verifica cada arquivo que guarda segredo (cofre de tokens, segredo de
cada cliente, chave de criptografia e banco de resultados) e reporta se ele está acessível
**apenas ao dono**.

```powershell
ai-bridge doctor --json | Select-String -Pattern "secrets" -Context 0,20
```

No Windows a restrição é feita por `icacls /inheritance:r /grant:r "<DONO>:F"` porque
`chmod 0600` ali só alterna "somente leitura". Se o relatório apontar entrada de ACL além do
dono, a causa típica é pasta cujo ACL o usuário não pode alterar (por exemplo, diretório
temporário gerenciado por sandbox). Ação: mover o `~/.ai-bridge` para uma pasta do usuário e
rodar `ai-bridge auth rotate <nome>` para regravar o segredo com permissão restrita.

O produto nunca grava segredo de cliente nem chave de resultados quando a restrição falha:
ele apaga o arquivo e falha com motivo. Só o cofre de tokens (que guarda **hash**, não
segredo) permanece, e aparece sinalizado no `doctor`.
