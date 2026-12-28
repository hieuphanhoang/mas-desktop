; What differs from electron-builder's own installer: a running app is asked to quit and never ended
; by force, a folder with other files is never used, and uninstalling says where the data stays.
!include "LogicLib.nsh"
!include "FileFunc.nsh"

Var masInUse
Var masTries
!ifndef BUILD_UNINSTALLER
  Var masTarget
  Var masLength
  Var masPart
!endif

; Windows opens the file of a running program for reading only.
!macro masCheckFile FILE
  ${If} ${FileExists} "${FILE}"
    ClearErrors
    FileOpen $0 "${FILE}" a
    ${If} ${Errors}
      StrCpy $masInUse "1"
    ${Else}
      FileClose $0
    ${EndIf}
    ClearErrors
  ${EndIf}
!macroend

!macro masCheckInUse DIR
  StrCpy $masInUse "0"
  !insertmacro masCheckFile "${DIR}\${APP_EXECUTABLE_FILENAME}"
  !insertmacro masCheckFile "${DIR}\resources\engine\python\python.exe"
!macroend

; The app answers --quit-for-update with its usual questions about working agents and unsaved text.
!macro masCloseApp DIR
  ${Do}
    !insertmacro masCheckInUse "${DIR}"
    ${If} $masInUse == "0"
      ${ExitDo}
    ${EndIf}
    DetailPrint "Waiting for ${PRODUCT_NAME} to quit."
    Exec '"${DIR}\${APP_EXECUTABLE_FILENAME}" --quit-for-update'
    ${For} $masTries 1 40 ; about 20 seconds
      Sleep 500
      !insertmacro masCheckInUse "${DIR}"
      ${If} $masInUse == "0"
        ${ExitFor}
      ${EndIf}
    ${Next}
    ${If} $masInUse == "0"
      ${ExitDo}
    ${EndIf}
    ${If} ${Silent}
      SetErrorLevel 3
      Quit
    ${EndIf}
    ${If} ${Cmd} `MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${PRODUCT_NAME} is still open, or one of its agents is still working.$\r$\n$\r$\nAnswer its question or quit it, then choose Retry. Nothing has been changed yet." IDCANCEL`
      SetErrorLevel 3
      Quit
    ${EndIf}
  ${Loop}
!macroend

!macro customCheckAppRunning
  !insertmacro masCloseApp "$INSTDIR"
  !ifndef BUILD_UNINSTALLER
    ; The older version may be in another folder.
    ReadRegStr $1 SHELL_CONTEXT "${INSTALL_REGISTRY_KEY}" InstallLocation
    ${If} $1 != ""
    ${AndIf} $1 != $INSTDIR
      !insertmacro masCloseApp "$1"
    ${EndIf}
  !endif
!macroend

; Refuses when OUTER is INNER or one of the folders above it. Capital letters make no difference.
!macro masRefuseWithin OUTER INNER DATA
  StrLen $masLength "${OUTER}\"
  StrCpy $masPart "${INNER}\" $masLength
  ${If} $masPart == "${OUTER}\"
    MessageBox MB_OK|MB_ICONSTOP "MAS keeps its data in ${DATA}. Choose another folder for the program: an upgrade or uninstall removes everything in it." /SD IDOK
    SetErrorLevel 4
    Quit
  ${EndIf}
!macroend

!macro masRefuseOverlap DATA
  !insertmacro masRefuseWithin "$masTarget" "${DATA}" "${DATA}"
  !insertmacro masRefuseWithin "${DATA}" "$masTarget" "${DATA}"
!macroend

; Uninstalling removes the whole install folder, so it must hold nothing else, now and later.
!macro customInit
  ClearErrors
  GetFullPathName $masTarget "$INSTDIR"
  ${If} ${Errors}
  ${OrIf} $masTarget == ""
    StrCpy $masTarget "$INSTDIR" ; its parent does not exist yet
  ${EndIf}
  ClearErrors
  !insertmacro masRefuseOverlap "$LOCALAPPDATA\${PRODUCT_NAME}"
  !insertmacro masRefuseOverlap "$LOCALAPPDATA\mas"
  ${If} $INSTDIR != "$LOCALAPPDATA\Programs\${APP_FILENAME}"
  ${AndIfNot} ${FileExists} "$INSTDIR\${UNINSTALL_FILENAME}"
    ${DirState} "$INSTDIR" $0
    ${If} $0 == 1
      MessageBox MB_OK|MB_ICONSTOP "$INSTDIR already holds other files. Choose an empty or new folder." /SD IDOK
      SetErrorLevel 4
      Quit
    ${EndIf}
  ${EndIf}
!macroend

; electron-builder keeps a copy of the installer for updates over the internet, which this app does not have.
!macro customInstall
  Delete "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}"
  ${GetParent} "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}" $0
  RMDir "$0"
!macroend

!macro customUnInstall
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/S" $R1
  ${If} ${Errors} ; started by a person: the one-click uninstaller makes itself silent only later
  ${AndIfNot} ${isUpdated}
    MessageBox MB_OK|MB_ICONINFORMATION "${PRODUCT_NAME} will now be removed. Your projects and your MAS data stay on this computer.$\r$\n$\r$\nThe data is in $LOCALAPPDATA\${PRODUCT_NAME}, or in the folder you chose at the first start. Installing ${PRODUCT_NAME} again continues with it."
  ${EndIf}
  ClearErrors
!macroend
