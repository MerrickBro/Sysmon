; --== SYSMON INSTALLER (INNO SETUP) ==--
; Build: ISCC /DAppVersion=2.9.0 installer.iss  (expects the packaged app in pkg\Sysmon)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B0E4C1F-5A0B-4E57-9D0E-3F6C2B1A7E90}
AppName=Sysmon
AppVersion={#AppVersion}
AppVerName=Sysmon {#AppVersion}
AppPublisher=MerrickBro
AppPublisherURL=https://github.com/MerrickBro/Sysmon
AppSupportURL=https://github.com/MerrickBro/Sysmon/issues
AppUpdatesURL=https://github.com/MerrickBro/Sysmon/releases
DefaultDirName={autopf}\Sysmon
DefaultGroupName=Sysmon
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=.
OutputBaseFilename=Sysmon Installer
SetupIconFile=assets\sysmon.ico
UninstallDisplayIcon={app}\Sysmon.exe
UninstallDisplayName=Sysmon
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no

[Tasks]
Name: "desktopicon"; Description: "Add a desktop shortcut"; Flags: unchecked
Name: "autostart"; Description: "Start Sysmon when I sign in"; Flags: unchecked

[Files]
Source: "pkg\Sysmon\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Sysmon"; Filename: "{app}\Sysmon.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Sysmon"; Filename: "{app}\Sysmon.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "schtasks.exe"; Parameters: "/Create /TN ""Sysmon"" /TR ""\""{app}\Sysmon.exe\"""" /SC ONLOGON /RL HIGHEST /F"; Flags: runhidden; Tasks: autostart
Filename: "{cmd}"; Parameters: "/C schtasks /Query /TN Sysmon && schtasks /Delete /TN ""MerrickBro Monitor"" /F"; Flags: runhidden; Tasks: autostart
Filename: "{app}\Sysmon.exe"; Description: "Start Sysmon"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\tools"
Type: files; Name: "{app}\sysmon.log"
Type: files; Name: "{app}\sysmon.old.log"
Type: files; Name: "{app}\Sysmon.old.exe"
Type: files; Name: "{app}\Sysmon.new.exe"
Type: files; Name: "{app}\update.zip"

[Code]
// -= Stop every program running out of the install folder =-
procedure StopOurs();
var
  Code: Integer;
begin
  Exec('powershell.exe', '-NoProfile -Command "Get-Process | Where-Object { $_.Path -like ''' + ExpandConstant('{app}') + '\*'' -and $_.Name -notlike ''unins*'' } | Stop-Process -Force"',
       '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopOurs();
  Result := '';
end;

// -= Sysmon removes what it set up itself; the two extra questions default to No =-
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Args: String;
  Code: Integer;
begin
  if Step <> usUninstall then
    exit;
  Args := '--uninstall --yes --keep-files';
  if SuppressibleMsgBox('Also delete your settings and history?' + #13#10 + #13#10 + 'No keeps them for a later install.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    Args := Args + ' --purge';
  if RegKeyExists(HKLM, 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO') or RegKeyExists(HKLM32, 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO') then
    if SuppressibleMsgBox('Also remove the PawnIO sensor driver?' + #13#10 + #13#10 + 'Other hardware tools (LibreHardwareMonitor, FanControl and others) use it too. If unsure, answer No.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      Args := Args + ' --pawnio';
  Exec(ExpandConstant('{app}\Sysmon.exe'), Args, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code);
  StopOurs();
end;
