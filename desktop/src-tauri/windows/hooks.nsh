; Running programs cannot be replaced or removed on Windows. Stop hosting first.
; The user's sites and settings in %USERPROFILE%\.speiihosting are never touched.
!macro STOP_SPEII_HOSTING
  ${If} ${FileExists} "$INSTDIR\speii-core\python.exe"
    DetailPrint "Stopping hosted sites..."
    nsExec::Exec '"$INSTDIR\speii-core\python.exe" -I -m speiihosting service stop'
    Pop $0
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro STOP_SPEII_HOSTING
  ; Files that a new version no longer has must not stay behind.
  RMDir /r "$INSTDIR\speii-core"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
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
