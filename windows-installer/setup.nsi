Unicode True
!include "MUI2.nsh"
!include "LogicLib.nsh"
Name "${APP_NAME}"
OutFile "${OUTPUT_FILE}"
!ifdef MACHINE_SCOPE
  RequestExecutionLevel admin
  InstallDir "$PROGRAMFILES32\${INSTALL_DIRECTORY}"
  !define REG_ROOT HKLM
  !define SHELL_CONTEXT all
!else
  RequestExecutionLevel user
  InstallDir "$LOCALAPPDATA\Programs\${INSTALL_DIRECTORY}"
  !define REG_ROOT HKCU
  !define SHELL_CONTEXT current
!endif
!define APP_KEY "Software\leesh0829\${APP_ID}"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\leesh0829.${APP_ID}"
InstallDirRegKey ${REG_ROOT} "${APP_KEY}" "InstallLocation"
Icon "${APP_ICON}"
UninstallIcon "${APP_ICON}"
VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey /LANG=1033 "ProductName" "${APP_NAME} Setup"
VIAddVersionKey /LANG=1033 "FileDescription" "${APP_NAME} installation wizard"
VIAddVersionKey /LANG=1033 "ProductVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "FileVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "leesh0829"
SetCompressor /SOLID lzma
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "Korean"
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  SetRegView 32
  SetShellVarContext ${SHELL_CONTEXT}
FunctionEnd
Function un.onInit
  SetRegView 32
  SetShellVarContext ${SHELL_CONTEXT}
FunctionEnd

Section "프로그램 (필수)"
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetOverwrite on
  ClearErrors
  File /oname=${APP_EXE} "${INPUT_EXE}"
  ${If} ${Errors}
    Abort "실행 중인 프로그램을 닫은 뒤 설치를 다시 실행해 주세요."
  ${EndIf}
  !ifdef DEFAULTS_DIRECTORY
    ; Existing user configuration is never replaced by bundled defaults.
    SetOutPath "$INSTDIR\Config"
    SetOverwrite off
    File /r "${DEFAULTS_DIRECTORY}\*.*"
    SetOverwrite on
    SetOutPath "$INSTDIR"
  !endif
  !ifdef DEFAULT_FILE
    SetOverwrite off
    File /oname=${DEFAULT_FILENAME} "${DEFAULT_FILE}"
    SetOverwrite on
  !endif
  WriteUninstaller "$INSTDIR\Uninstall-${APP_ID}.exe"
  WriteRegStr ${REG_ROOT} "${APP_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr ${REG_ROOT} "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr ${REG_ROOT} "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr ${REG_ROOT} "${UNINSTALL_KEY}" "Publisher" "leesh0829"
  WriteRegStr ${REG_ROOT} "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr ${REG_ROOT} "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\${APP_EXE},0"
  WriteRegStr ${REG_ROOT} "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall-${APP_ID}.exe$\"'
  WriteRegStr ${REG_ROOT} "${UNINSTALL_KEY}" "QuietUninstallString" '$\"$INSTDIR\Uninstall-${APP_ID}.exe$\" /S'
  WriteRegDWORD ${REG_ROOT} "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD ${REG_ROOT} "${UNINSTALL_KEY}" "NoRepair" 1
  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\Uninstall.lnk" "$INSTDIR\Uninstall-${APP_ID}.exe"
SectionEnd

Section "바탕화면 바로가기"
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}"
SectionEnd

Section "Uninstall"
  ; Only installer-owned files are removed. No recursive directory deletion,
  ; configuration removal or AppData access is allowed here.
  ClearErrors
  Delete "$INSTDIR\${APP_EXE}"
  ${If} ${Errors}
    SetErrorLevel 1
    Abort "프로그램을 닫은 뒤 다시 제거해 주세요."
  ${EndIf}
  Delete "$INSTDIR\Uninstall-${APP_ID}.exe"
  RMDir "$INSTDIR"
  ; An older installation must not unregister a newer installation elsewhere.
  ReadRegStr $0 ${REG_ROOT} "${APP_KEY}" "InstallLocation"
  StrCmp $0 "$INSTDIR" 0 uninstall_done
  Delete "$DESKTOP\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\Uninstall.lnk"
  RMDir "$SMPROGRAMS\${APP_NAME}"
  DeleteRegKey ${REG_ROOT} "${UNINSTALL_KEY}"
  DeleteRegKey ${REG_ROOT} "${APP_KEY}"
  uninstall_done:
SectionEnd
