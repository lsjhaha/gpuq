Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "x64.nsh"
SetCompressor /SOLID lzma
!define GPUQ_VERSION "0.5.0"
Name "GPUQ Desktop"
OutFile "${BUILD}/GPUQ-Desktop-${GPUQ_VERSION}-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\GPUQ"
VIProductVersion "${GPUQ_VERSION}.0"
VIAddVersionKey "ProductName" "GPUQ Desktop"
VIAddVersionKey "FileDescription" "GPUQ Desktop Installer"
VIAddVersionKey "ProductVersion" "${GPUQ_VERSION}"
VIAddVersionKey "FileVersion" "${GPUQ_VERSION}"
VIAddVersionKey "LegalCopyright" "GPUQ contributors"
!define MUI_WELCOMEPAGE_TEXT "GPUQ Desktop includes the web interface, scheduler, TensorBoard and command line.$\r$\n$\r$\nTry the sandbox from the desktop shortcut. Open GPUQ SSH from the Start menu to connect to your lab servers.$\r$\n$\r$\nBefore upgrading, choose Stop GPUQ from the Start menu."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION OpenGPUQ
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function OpenGPUQ
  ExecShell "open" "$DESKTOP\GPUQ.lnk"
FunctionEnd

Function .onInit
  ${If} ${RunningX64}
  ${Else}
    MessageBox MB_OK "GPUQ Desktop requires 64-bit Windows." /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

Section
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${BUILD}/bundle/*"
  CreateDirectory "$SMPROGRAMS\GPUQ"
  CreateShortcut "$DESKTOP\GPUQ.lnk" "$INSTDIR\runtime\pythonw.exe" '-X utf8 "$INSTDIR\launcher.py"'
  CreateShortcut "$SMPROGRAMS\GPUQ\GPUQ.lnk" "$INSTDIR\runtime\pythonw.exe" '-X utf8 "$INSTDIR\launcher.py"'
  CreateShortcut "$SMPROGRAMS\GPUQ\GPUQ SSH.lnk" "$INSTDIR\runtime\pythonw.exe" '-X utf8 "$INSTDIR\launcher.py" --ssh'
  CreateShortcut "$SMPROGRAMS\GPUQ\Edit allowed hosts.lnk" "$INSTDIR\runtime\pythonw.exe" '-X utf8 "$INSTDIR\launcher.py" --configure'
  CreateShortcut "$SMPROGRAMS\GPUQ\Stop GPUQ.lnk" "$INSTDIR\runtime\pythonw.exe" '-X utf8 "$INSTDIR\launcher.py" --stop'
  CreateShortcut "$SMPROGRAMS\GPUQ\GPUQ Terminal.lnk" "$SYSDIR\cmd.exe" '/K cd /d "$INSTDIR"'
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GPUQDesktop" "DisplayName" "GPUQ Desktop"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GPUQDesktop" "DisplayVersion" "${GPUQ_VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GPUQDesktop" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\GPUQ.lnk"
  Delete "$SMPROGRAMS\GPUQ\GPUQ.lnk"
  Delete "$SMPROGRAMS\GPUQ\GPUQ SSH.lnk"
  Delete "$SMPROGRAMS\GPUQ\Edit allowed hosts.lnk"
  Delete "$SMPROGRAMS\GPUQ\Stop GPUQ.lnk"
  Delete "$SMPROGRAMS\GPUQ\GPUQ Terminal.lnk"
  RMDir "$SMPROGRAMS\GPUQ"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GPUQDesktop"
  Delete "$INSTDIR\gpuq.cmd"
  Delete "$INSTDIR\launcher.py"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\THIRD_PARTY_NOTICES.txt"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\backend"
  RMDir /r "$INSTDIR\web"
  RMDir /r "$INSTDIR\skills"
  RMDir /r "$INSTDIR\scripts"
  RMDir /r "$INSTDIR\docs"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
