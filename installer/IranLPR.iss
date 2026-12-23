; Iran LPR Parking — Inno Setup installer script (v1.12.0)
; Build: installer\build-installer.bat  (requires Inno Setup 6 on Windows)
;
; Behaviour:
;   - Fresh install: copies the staged app to {autopf}\IranLPR, creates shortcuts,
;     registers the uninstaller. User data folder gets Modify rights for Users.
;   - Existing installation is detected automatically and the wizard offers:
;       Repair    — refresh program files + shortcuts, keep everything (data, config)
;       Reinstall — Repair + delete .venv so the Python environment is rebuilt
;       Uninstall now — run the uninstaller (asks about keeping data)
;   - cloud.json is never overwritten if it already exists (onlyifdoesntexist).
;   - Uninstall (Control Panel / Start Menu) asks whether to keep local data.

#define MyAppName "Iran LPR Parking"
#define MyAppVersion "1.12.0"
#define MyAppPublisher "Iran LPR"
#define MyAppURL "https://github.com/aliam664/par"
#define MyAppGuid "{{9F8A9C2E-4A1D-4E5B-9C3A-7D2F1A6B8E01}"

[Setup]
AppId={#MyAppGuid}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={autopf}\IranLPR
DefaultGroupName=Iran LPR
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
OutputDir=..\dist
OutputBaseFilename=IranLPR-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
WizardResizable=no
SetupIconFile=IranLPR.ico
UninstallDisplayIcon={app}\IranLPR.ico
ShowLanguageDialog=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: checkedonce

[Dirs]
Name: "{app}"; Permissions: users-modify
Name: "{app}\data"; Permissions: users-modify
Name: "{app}\backups"; Permissions: users-modify

[Files]
; Staged application payload (created by build-installer.bat; clean copy of the project)
Source: "..\stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; User configuration: install only if missing, so Repair/Reinstall never clobber it
Source: "..\stage-cloud\cloud.json"; DestDir: "{app}"; Flags: onlyifdoesntexist

[Icons]
Name: "{group}\Iran LPR"; Filename: "{app}\run.bat"; WorkingDir: "{app}"; IconFilename: "{app}\IranLPR.ico"; Comment: "Start Iran LPR Parking"
Name: "{group}\Repair / Reinstall"; Filename: "{app}\IranLPR-Setup.exe"; Parameters: "/REPAIR"; WorkingDir: "{app}"; IconFilename: "{app}\IranLPR.ico"; Comment: "Repair or reinstall Iran LPR Parking"
Name: "{group}\Uninstall Iran LPR"; Filename: "{app}\unins000.exe"; IconFilename: "{app}\IranLPR.ico"
Name: "{autodesktop}\Iran LPR"; Filename: "{app}\run.bat"; WorkingDir: "{app}"; IconFilename: "{app}\IranLPR.ico"; Tasks: desktopicon

[Run]
Filename: "cmd.exe"; Parameters: "/c ""{app}\run.bat"""; Description: "Launch Iran LPR Parking now"; Flags: postinstall nowait skipifsilent unchecked

[Code]
var
  ModePage: TInputOptionWizardPage;
  InstallMode: String;
  KeepDataOnUninstall: Boolean;

function HasParam(const P: String): Boolean;
begin
  Result := Pos(Uppercase(P), Uppercase(ExpandConstant('{cmd}'))) > 0;
end;

function IsInstalled: Boolean;
begin
  Result := RegKeyExists(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{9F8A9C2E-4A1D-4E5B-9C3A-7D2F1A6B8E01}_is1')
            or FileExists(ExpandConstant('{app}\supervisor.py'));
end;

procedure InitializeWizard;
begin
  InstallMode := 'install';
  if HasParam('/REINSTALL') then
    InstallMode := 'reinstall'
  else if HasParam('/REPAIR') then
    InstallMode := 'repair';

  if IsInstalled then begin
    ModePage := CreateInputOptionPage(wpWelcome,
      'Existing installation detected',
      'What do you want to do?',
      'Iran LPR Parking is already installed on this computer.' #13#10#13#10 +
      'Repair: refresh program files and shortcuts. Your settings, history and photos stay untouched.' #13#10#13#10 +
      'Reinstall: Repair plus rebuild the Python environment from scratch (first start after this needs internet once).' #13#10#13#10 +
      'Uninstall now: remove the program (you will be asked whether to keep your data).',
      True, False);
    ModePage.Add('Repair (recommended)');
    ModePage.Add('Reinstall from scratch');
    ModePage.Add('Uninstall now');
    if InstallMode = 'reinstall' then
      ModePage.Values[1] := True
    else
      ModePage.Values[0] := True;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  if Assigned(ModePage) and (CurPageID = ModePage.ID) then begin
    if ModePage.Values[2] then begin
      if FileExists(ExpandConstant('{app}\unins000.exe')) then
        Exec(ExpandConstant('{app}\unins000.exe'), '/SILENT /SUPPRESSMSGBOXES /NORESTART',
             '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
      Abort;
    end;
    if ModePage.Values[1] then
      InstallMode := 'reinstall'
    else
      InstallMode := 'repair';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPreInstall then begin
    if InstallMode = 'reinstall' then
      DelTree(ExpandConstant('{app}\.venv'), True, True, False);
  end;
  if CurStep = ssPostInstall then begin
    { Keep a copy of setup inside the app folder so the
      "Repair / Reinstall" shortcut keeps working after install. }
    try
      CopyFile(ExpandConstant('{srcexe}'), ExpandConstant('{app}\IranLPR-Setup.exe'), False);
    except
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = ssUninstall then begin
    KeepDataOnUninstall := True;
    if not UninstallSilent then
      KeepDataOnUninstall := (MsgBox('Keep your settings, history and photos? (Recommended: Yes)' #13#10#13#10#13#10 +
        'Choose No only if you want to permanently delete all local data.',
        mbConfirmation, MB_YESNO) = IDYES);
  end;
  if CurUninstallStep = ssPostUninstall then begin
    if not KeepDataOnUninstall then begin
      DelTree(ExpandConstant('{app}\data'), True, True, False);
      DelTree(ExpandConstant('{app}\backups'), True, True, False);
      DeleteFile(ExpandConstant('{app}\cloud.json'));
    end;
  end;
end;
