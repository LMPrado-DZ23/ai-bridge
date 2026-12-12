# Instalação no Windows

## Opção 1 — portátil (disponível hoje)

1. Baixe `AI-Bridge-Windows.exe` em https://github.com/LMPrado-DZ23/ai-bridge/releases/latest
2. Coloque em qualquer pasta e execute.
3. Opcional: botão direito → **Fixar na barra de tarefas** (mecanismo oficial do Windows).

Requisitos: Windows 10/11 x64 com WebView2 (presente por padrão).

## Opção 2 — instalador (smoke local validado em 2026-12-12)

O instalador é gerado por `installer/ai-bridge.nsi` (NSIS 3) e empacotado pelo workflow
`.github/workflows/installer.yml`, acionado manualmente (**não publica release**).

O que ele faz (por usuário, sem UAC):

| Item | Comportamento |
|---|---|
| Destino | `%LOCALAPPDATA%\Programs\AI Bridge` |
| Menu Iniciar | **AI Bridge** e **AI Bridge (bandeja)** |
| Área de trabalho | atalho opcional |
| Autostart | opcional (`HKCU\...\Run`, reversível pelo app) |
| Desinstalador | registrado em “Aplicativos e recursos” |
| Configurações | `~/.ai-bridge` é **preservada** na desinstalação |

O instalador foi gerado como `dist\AI-Bridge-Setup.exe`, instalado silenciosamente no caminho padrão e
em um caminho de teste com espaços e acento; `AI-Bridge.exe`, `ai-bridge-cli.exe` e `Uninstall.exe`
foram conferidos por hash, e o ciclo instalação/desinstalação/reinstalação passou. Um ciclo
descartável adicional `0.9.0 → 1.0.0 → 0.9.0` verificou upgrade, rollback, limpeza e preservação
do digest de `~/.ai-bridge`; a evidência está no run local. O autostart é opt-in e não é criado
na instalação padrão.
Esse smoke não substitui a homologação em máquinas limpas Windows 10 e Windows 11, assinatura ou SmartScreen.

Para gerar localmente:

```powershell
pip install -r requirements-build.txt
python -m PyInstaller build.spec --noconfirm --clean
python -m PyInstaller build_cli.spec --noconfirm --clean
python scripts\build_installer.py   # gera dist\AI-Bridge-Setup.exe
```

Se `makensis` não estiver instalado: `winget install NSIS.NSIS`.

## Verificação de integridade

O job do instalador grava `dist/SHA256SUMS.txt`. Confira com:

```powershell
Get-FileHash .\AI-Bridge-Setup.exe -Algorithm SHA256
```

## Fixar na barra de tarefas

O Windows não permite fixar programaticamente sem APIs não documentadas; o caminho oficial é
abrir o app e usar **botão direito no ícone → Fixar na barra de tarefas**. O instalador deixa o
atalho no Menu Iniciar para isso.

## Desinstalar

Configurações → Aplicativos → AI Bridge → Desinstalar (ou `Uninstall.exe` na pasta).
As configurações em `~/.ai-bridge` permanecem; apague a pasta se quiser remover tudo.
