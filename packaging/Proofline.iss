; Inno Setup script for the Proofline installer. Built by packaging/build.ps1, which passes
; /DAppVersion=<version> and runs after PyInstaller has made dist\Proofline\.
; Per-user install: no administrator rights, installs to %LOCALAPPDATA%\Programs\Proofline.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Proofline"
#define AppExe "Proofline.exe"
#define AppUserModelId "PiratesIRC.Proofline"
#define RepoUrl "https://github.com/PiratesIRC/Proofline"

[Setup]
; Never change AppId: Windows uses it to recognise upgrades and the uninstaller.
AppId={{B1641BEB-8989-45E0-A419-805D98FFF54E}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=PiratesIRC
AppPublisherURL={#RepoUrl}
AppSupportURL={#RepoUrl}/issues
AppUpdatesURL={#RepoUrl}/releases
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Windows 10 version 1809, the oldest Windows that Qt 6 supports.
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename={#AppName}-{#AppVersion}-setup
SetupIconFile=..\build\app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; The portable marker is added only to the portable zip, never installed.
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Excludes: "portable.txt"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; The AppUserModelID matches the one the app sets, so notifications show Proofline and its icon.
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelId}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelId}"; Tasks: desktopicon

[Registry]
; Written by the app itself; listed here only so the uninstaller removes them.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "{#AppName}"; Flags: uninsdeletevalue dontcreatekey
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\{#AppUserModelId}"; ValueType: none; Flags: uninsdeletekey dontcreatekey

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#AppExe} /F"; Flags: runhidden; RunOnceId: "StopProofline"

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

{ Close every running Proofline.exe, whatever folder it runs from. CloseApplications closes only
  copies in the install folder; an older copy elsewhere (started by a stale Start with Windows
  entry) would keep app.lock, so the new exe would exit and the old one would keep running. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM {#AppExe} /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;

{ A Start with Windows entry that exists is pointed at this install (same form the app writes:
  the quoted exe path), so the next sign-in starts the new copy even after a silent install,
  which does not start the app. No entry is created when the user turned the setting off. }
procedure CurStepChanged(CurStep: TSetupStep);
var
  Current, Wanted: String;
begin
  if CurStep <> ssPostInstall then
    Exit;
  Wanted := '"' + ExpandConstant('{app}\{#AppExe}') + '"';
  if RegQueryStringValue(HKCU, RunKey, '{#AppName}', Current) and (CompareText(Current, Wanted) <> 0) then
  begin
    Log('Start with Windows pointed at ' + Current + '; changing it to ' + Wanted);
    RegWriteStringValue(HKCU, RunKey, '{#AppName}', Wanted);
  end;
end;
