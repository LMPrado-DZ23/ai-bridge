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
