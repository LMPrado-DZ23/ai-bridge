; AI Bridge — instalador Windows (NSIS 3 / Modern UI 2)
; Build: python scripts\build_installer.py  (lê a versão de ai_bridge/version.py)
; Requer dist\AI-Bridge\AI-Bridge.exe gerado por `pyinstaller build.spec` e NSIS 3 instalado.

Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"

!define APP_NAME "AI Bridge"
!define APP_EXE "AI-Bridge.exe"
!define CLI_EXE "ai-bridge-cli.exe"
; APP_VERSION e APP_VERSION4 são passados pelo build script (nunca fixos aqui).
!ifndef APP_VERSION
  !error "Defina APP_VERSION: makensis -DAPP_VERSION=1.0.0 installer\ai-bridge.nsi"
!endif
!ifndef APP_VERSION4
  !define APP_VERSION4 "${APP_VERSION}.0"
!endif
!define APP_PUBLISHER "DZ23"
!define APP_URL "https://github.com/LMPrado-DZ23/ai-bridge"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\AIBridge"
!define RUN_KEY "Software\Microsoft\Windows\CurrentVersion\Run"

Name "${APP_NAME}"
!ifndef ROOT
  !define ROOT "${__FILEDIR__}\.."
!endif
!define GUI_DIR "${ROOT}\dist\AI-Bridge"
!ifdef OUTFILE
  OutFile "${OUTFILE}"
!else
  OutFile "${ROOT}\dist\AI-Bridge-Setup.exe"
!endif
InstallDir "$LOCALAPPDATA\Programs\AI Bridge"
InstallDirRegKey HKCU "Software\AI Bridge" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
VIProductVersion "${APP_VERSION4}"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"
VIAddVersionKey "CompanyName" "${APP_PUBLISHER}"
VIAddVersionKey "FileDescription" "Instalador do AI Bridge"
VIAddVersionKey "FileVersion" "${APP_VERSION4}"
VIAddVersionKey "LegalCopyright" "${APP_PUBLISHER}"

; ── Páginas ────────────────────────────────────────────────────────────────
!define MUI_ABORTWARNING
!define MUI_ICON "${ROOT}\ai_bridge\ui\assets\icons\ai-bridge.ico"
!define MUI_UNICON "${ROOT}\ai_bridge\ui\assets\icons\ai-bridge.ico"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP_EXE}"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "PortugueseBR"

; ── Instalação ─────────────────────────────────────────────────────────────
Section "AI Bridge (obrigatório)" SecCore
  SectionIn RO
  ; Instalação por usuário: atalhos e registro em HKCU, não em all-users.
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  ; GUI onedir: todos os DLLs/runtime ficam visíveis ao lado do executável.
  File /r "${GUI_DIR}\*"
  ; CLI onedir: inclui o executável e o diretório interno; mantém compatibilidade
  ; com o layout legado one-file para builds antigos.
  !if /FileExists "${ROOT}\dist\ai-bridge-cli\ai-bridge-cli.exe"
    File /r "${ROOT}\dist\ai-bridge-cli\*"
  !else
    !if /FileExists "${ROOT}\dist\${CLI_EXE}"
    File "${ROOT}\dist\${CLI_EXE}"
    !endif
  !endif
  File "${ROOT}\ai_bridge\ui\assets\icons\ai-bridge.ico"

  WriteRegStr HKCU "Software\AI Bridge" "InstallDir" "$INSTDIR"

  ; Menu Iniciar
  CreateDirectory "$SMPROGRAMS\AI Bridge"
  CreateShortcut "$SMPROGRAMS\AI Bridge\AI Bridge.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\ai-bridge.ico" 0
  CreateShortcut "$SMPROGRAMS\AI Bridge\AI Bridge (bandeja).lnk" "$INSTDIR\${APP_EXE}" "--tray" "$INSTDIR\ai-bridge.ico" 0

  ; Desinstalador + registro de aplicativos
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKCU "${UNINST_KEY}" "URLInfoAbout" "${APP_URL}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\ai-bridge.ico"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
SectionEnd

Section "Atalho na área de trabalho" SecDesktop
  SetShellVarContext current
  CreateShortcut "$DESKTOP\AI Bridge.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\ai-bridge.ico" 0
SectionEnd

Section "Iniciar com o Windows (na bandeja)" SecAutostart
  SetShellVarContext current
  WriteRegStr HKCU "${RUN_KEY}" "AI Bridge" '"$INSTDIR\${APP_EXE}" --tray'
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCore} "Aplicativo, CLI (quando construída), atalhos do Menu Iniciar e desinstalador."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "Cria um atalho na área de trabalho."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecAutostart} "Inicia o AI Bridge na bandeja junto com o Windows (reversível pelo próprio app)."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

; Autostart é opt-in: a instalação padrão não altera HKCU\...\Run.
Function .onInit
  SectionSetFlags ${SecAutostart} 0
FunctionEnd

; ── Desinstalação ──────────────────────────────────────────────────────────
Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\AI Bridge.lnk"
  Delete "$SMPROGRAMS\AI Bridge\AI Bridge.lnk"
  Delete "$SMPROGRAMS\AI Bridge\AI Bridge (bandeja).lnk"
  RMDir "$SMPROGRAMS\AI Bridge"

  DeleteRegValue HKCU "${RUN_KEY}" "AI Bridge"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\AI Bridge"

  Delete "$INSTDIR\${APP_EXE}"
  Delete "$INSTDIR\${CLI_EXE}"
  Delete "$INSTDIR\ai-bridge.ico"
  Delete "$INSTDIR\Uninstall.exe"
  ; O GUI onedir instala _internal/ com DLLs e módulos nativos.
  RMDir /r "$INSTDIR"

  ; Configurações do usuário (~/.ai-bridge) são preservadas de propósito.
SectionEnd
