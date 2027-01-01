; Running programs cannot be replaced or removed on Windows. Stop hosting first.
; The user's sites and settings in %USERPROFILE%\.speiihosting, or in the data folder
; they chose, are never touched.
!macro STOP_SPEII_HOSTING
  ${If} ${FileExists} "$INSTDIR\speii-core\python.exe"
    DetailPrint "Stopping hosted sites..."
    nsExec::Exec '"$INSTDIR\speii-core\python.exe" -I -m speiihosting service stop'
    Pop $0
  ${EndIf}
!macroend

; Sets $R9 to 1 while something still runs from this file.
!macro SPEII_IN_USE path
  StrCpy $R9 0
  ${If} ${FileExists} "${path}"
    ClearErrors
    FileOpen $R8 "${path}" a
    ${If} ${Errors}
      StrCpy $R9 1
    ${Else}
      FileClose $R8
    ${EndIf}
    ClearErrors
  ${EndIf}
!macroend

; The same, after up to 10 seconds of waiting for it to end.
!macro SPEII_WAIT_FREE path
  ${For} $R7 1 40
    !insertmacro SPEII_IN_USE "${path}"
    ${If} $R9 = 0
      ${Break}
    ${EndIf}
    Sleep 250
  ${Next}
!macroend

!macro SPEII_STILL_OPEN text
  ${If} $PassiveMode <> 1
    MessageBox MB_OK|MB_ICONEXCLAMATION "${text}" /SD IDOK
  ${EndIf}
  Abort "${text}"
!macroend

; Close the app before anything is changed. Tauri checks for an open app too, but only
; after the steps below, and on ARM computers it cannot close it: a part of Windows that
; translates programs holds the file as well. The update then stopped with half an app.
!macro CLOSE_SPEII_APP
  !insertmacro SPEII_IN_USE "$INSTDIR\${MAINBINARYNAME}.exe"
  ${If} $R9 = 1
    ${IfNot} ${Silent}
    ${AndIf} $PassiveMode <> 1
      ${If} ${Cmd} `MessageBox MB_OKCANCEL|MB_ICONINFORMATION "${PRODUCTNAME} is open. Click OK to close it and continue." IDCANCEL`
        Abort "Nothing was changed."
      ${EndIf}
    ${EndIf}
    DetailPrint "Closing ${PRODUCTNAME}..."
    StrCpy $R1 0
    ${Do}
      FindWindow $R1 "" "${PRODUCTNAME}" "" $R1
      ${If} $R1 = 0
        ${Break}
      ${EndIf}
      ; Another program's window can have the same title, such as a folder.
      StrCpy $R5 ""
      System::Call 'user32::GetWindowThreadProcessId(p R1, *i .R3)'
      System::Call 'kernel32::OpenProcess(i 0x1000, i 0, i R3) p .R4'
      System::Call 'kernel32::QueryFullProcessImageNameW(p R4, i 0, w .R5, *i ${NSIS_MAX_STRLEN})'
      System::Call 'kernel32::CloseHandle(p R4)'
      ${If} $R5 == "$INSTDIR\${MAINBINARYNAME}.exe"
        System::Call 'user32::PostMessageW(p R1, i 0x10, p 0, p 0)'
      ${EndIf}
    ${Loop}
    !insertmacro SPEII_WAIT_FREE "$INSTDIR\${MAINBINARYNAME}.exe"
    ${If} $R9 = 1
      !insertmacro SPEII_STILL_OPEN "${PRODUCTNAME} is still open. Close it and try again. Nothing was changed."
    ${EndIf}
  ${EndIf}
!macroend

; Tauri writes a shortcut in two steps. Where the desktop is a synced or shared folder,
; such as a Mac's in Parallels, the unfinished one is taken and stays blank. So finish it
; in a private folder and put it on the desktop in one step.
!macro PUT_DESKTOP_SHORTCUT
  InitPluginsDir
  CreateShortcut "$PLUGINSDIR\${PRODUCTNAME}.lnk" "$INSTDIR\${MAINBINARYNAME}.exe" "" "$INSTDIR\${MAINBINARYNAME}.exe" 0
  !insertmacro SetLnkAppUserModelId "$PLUGINSDIR\${PRODUCTNAME}.lnk"
  Delete "$DESKTOP\${PRODUCTNAME}.lnk"
  CopyFiles /SILENT "$PLUGINSDIR\${PRODUCTNAME}.lnk" "$DESKTOP\${PRODUCTNAME}.lnk"
  ; Explorer shows the new icon at once.
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
!macroend

!macro NSIS_HOOK_PREFINISHPAGE
  Function PutDesktopShortcut
    !insertmacro PUT_DESKTOP_SHORTCUT
  FunctionEnd
  !undef MUI_FINISHPAGE_SHOWREADME_FUNCTION
  !define MUI_FINISHPAGE_SHOWREADME_FUNCTION PutDesktopShortcut
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ; Also repairs the blank one that version 0.4.0 left.
  ${If} ${FileExists} "$DESKTOP\${PRODUCTNAME}.lnk"
    !insertmacro PUT_DESKTOP_SHORTCUT
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro CLOSE_SPEII_APP
  !insertmacro STOP_SPEII_HOSTING
  !insertmacro SPEII_WAIT_FREE "$INSTDIR\speii-core\python.exe"
  ${If} $R9 = 1
    !insertmacro SPEII_STILL_OPEN "${PRODUCTNAME} is still in use, perhaps in a terminal. Close it and try again."
  ${EndIf}
  ; Files that a new version no longer has must not stay behind.
  RMDir /r "$INSTDIR\speii-core"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro CLOSE_SPEII_APP
  ${If} $UpdateMode <> 1
    ${If} ${FileExists} "$INSTDIR\speii-core\python.exe"
      nsExec::Exec '"$INSTDIR\speii-core\python.exe" -I -m speiihosting config set autostart off'
      Pop $0
    ${EndIf}
  ${EndIf}
  !insertmacro STOP_SPEII_HOSTING
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ; Python writes compiled caches that the installer did not create.
  RMDir /r "$INSTDIR\speii-core"
!macroend
