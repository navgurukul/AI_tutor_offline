; AI Tutor: the Windows installer for test builds. Needs Inno Setup 6.6 or later.
;
; One screen: what this laptop has, an optional school ID, and Install. Setup then copies the
; payload to Program Files, installs the Microsoft Visual C++ runtime if the laptop's is older,
; checks that the bundled Python and Ollama really run, and opens the AI Tutor as the signed-in
; user (never as the administrator who ran Setup).
;
; Build the payload first (backend/tools/payload/build_payload.py), then, on Windows:
;   ISCC.exe /DPayload=C:\src\build\payload /DAppVersion=0.1.0 /DBuildId=1d64d1c /DPayloadMB=3800 AITutor.iss
; .github/workflows/windows-installer.yml does both. Keep this file ASCII: ISCC reads it as ANSI.

#ifndef Payload
  #define Payload "..\..\build\payload"
#endif
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#ifndef BuildId
  #define BuildId "local"
#endif
#ifndef PayloadMB
  #define PayloadMB "4000"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\build\installer"
#endif
; Must match vc_redist in packaging/pins/runtime.json; the payload build checks.
#define VCRedistVersion "14.44.35211.0"

[Setup]
AppId={{6E3B2D8A-4C1F-4B7E-A5D2-9F0C8E1B7A34}
AppName=AI Tutor
AppVersion={#AppVersion}
AppVerName=AI Tutor {#AppVersion} ({#BuildId})
DefaultDirName={autopf}\AITutor
; Program Files only: school AppLocker rules allow programs to run from there (08 section 1).
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern dynamic windows11
WizardSmallImageFile=wizard-small-55.bmp,wizard-small-69.bmp,wizard-small-83.bmp,wizard-small-110.bmp
WizardImageAlphaFormat=premultiplied
SetupIconFile=aitutor.ico
UninstallDisplayIcon={app}\launcher\aitutor.ico
UninstallDisplayName=AI Tutor
SetupLogging=yes
OutputDir={#OutputDir}
OutputBaseFilename=AITutor-Setup-{#AppVersion}-{#BuildId}
; The models barely compress, so they are stored; the rest, mostly Python, compresses well.
Compression=lzma2/fast
SolidCompression=no
LZMAUseSeparateProcess=yes
; About 4 GB: a small Setup .exe and one .bin beside it, which keeps the .exe quick to start
; and signable. Testers copy both files.
DiskSpanning=yes
DiskSliceSize=max
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no

[Dirs]
; Everything a student's session writes, writable by every user of the laptop (08 section 2).
Name: "{commonappdata}\AITutor"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{commonappdata}\AITutor\data"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{commonappdata}\AITutor\logs"; Permissions: users-modify; Flags: uninsneveruninstall
; Ollama 0.40 needs this folder to exist; it cannot create it in a read-only Program Files.
Name: "{app}\models\ollama\manifests-v2"

[InstallDelete]
; An upgrade replaces the app whole, so no file from an older build lingers.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\ollama"
Type: filesandordirs; Name: "{app}\models"
Type: filesandordirs; Name: "{app}\web"
Type: filesandordirs; Name: "{app}\profiles"
Type: filesandordirs; Name: "{app}\launcher"

[Files]
Source: "{#Payload}\*"; Excludes: "\redist\*,\models\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs
Source: "{#Payload}\models\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs nocompression
Source: "{#Payload}\redist\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: ignoreversion; Check: VCRedistNeeded

[Icons]
Name: "{autoprograms}\AI Tutor"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\aitutor_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\launcher\aitutor.ico"; Comment: "Ask questions about your textbooks, offline"
Name: "{autodesktop}\AI Tutor"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\aitutor_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\launcher\aitutor.ico"; Comment: "Ask questions about your textbooks, offline"
Name: "{autoprograms}\AI Tutor Logs"; Filename: "{app}\python\python.exe"; Parameters: "-m ai_tutor.api.telemetry.viewer"; WorkingDir: "{app}"; IconFilename: "{app}\launcher\aitutor.ico"; Comment: "Open the AI Tutor's logs, for support"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{commonappdata}\AITutor\cache"

[Code]
const
  RecommendedRamMB = 7400;  { an "8 GB" laptop shows Windows about 7.7 GB }
  DataRoomMB = 1024;        { room for students' books, history and logs }

type
  TMemoryStatusEx = record
    dwLength: Cardinal;
    dwMemoryLoad: Cardinal;
    ullTotalPhys: Int64;
    ullAvailPhys: Int64;
    ullTotalPageFile: Int64;
    ullAvailPageFile: Int64;
    ullTotalVirtual: Int64;
    ullAvailVirtual: Int64;
    ullAvailExtendedVirtual: Int64;
  end;

function GlobalMemoryStatusEx(var Buffer: TMemoryStatusEx): Integer;
  external 'GlobalMemoryStatusEx@kernel32.dll stdcall';

var
  StartPage: TWizardPage;
  SiteIdEdit: TNewEdit;
  RamMB, FreeMB, NeededMB: Int64;
  CheckPassed: Boolean;

function GetRamMB: Int64;
var
  Status: TMemoryStatusEx;
begin
  Status.dwLength := 64;
  if GlobalMemoryStatusEx(Status) <> 0 then
    Result := Status.ullTotalPhys div 1048576
  else
    Result := 0;
end;

function GetFreeMB: Int64;
var
  Free, Total: Int64;
begin
  if GetSpaceOnDisk64(ExtractFileDrive(ExpandConstant('{autopf}')), Free, Total) then
    Result := Free div 1048576
  else
    Result := -1;
end;

function GB(MB: Int64): String;
begin
  Result := IntToStr(MB div 1024) + '.' + IntToStr((MB mod 1024) * 10 div 1024) + ' GB';
end;

function AddLabel(Top: Integer; Caption: String): TNewStaticText;
begin
  Result := TNewStaticText.Create(StartPage);
  Result.Parent := StartPage.Surface;
  Result.Top := Top;
  Result.Left := 0;
  Result.Width := StartPage.SurfaceWidth;
  Result.WordWrap := True;
  Result.Caption := Caption;
end;

{ One line of the laptop check: a green tick, or an orange "!" when it falls short. }
function AddCheck(Top: Integer; Ok: Boolean; Text: String): Integer;
var
  Mark, Line: TNewStaticText;
begin
  Mark := AddLabel(Top, '');
  Mark.Width := ScaleX(16);
  Mark.Font.Style := [fsBold];
  if Ok then
  begin
    Mark.Caption := #$2713;
    Mark.Font.Color := $3C8C2E;
  end
  else
  begin
    Mark.Caption := '!';
    Mark.Font.Color := $0066E0;
  end;
  Line := AddLabel(Top, Text);
  Line.Left := ScaleX(20);
  Line.Width := StartPage.SurfaceWidth - ScaleX(20);
  Result := Top + Line.Height + ScaleY(6);
end;

procedure InitializeWizard;
var
  Top: Integer;
  Heading, SiteLabel, Note: TNewStaticText;
begin
  RamMB := GetRamMB;
  FreeMB := GetFreeMB;
  NeededMB := {#PayloadMB} + DataRoomMB;

  StartPage := CreateCustomPage(wpWelcome, 'Install AI Tutor',
    'Ask questions about your textbooks, by voice or text. Everything runs on this laptop; nothing goes over the internet.');

  Heading := AddLabel(0, 'This laptop');
  Heading.Font.Style := [fsBold];
  Top := Heading.Height + ScaleY(8);
  Top := AddCheck(Top, True, '64-bit Windows 10 or 11');
  Top := AddCheck(Top, (RamMB = 0) or (RamMB >= RecommendedRamMB),
    'Memory: ' + GB(RamMB) + ' (8 GB needed)');
  Top := AddCheck(Top, (FreeMB < 0) or (FreeMB >= NeededMB),
    'Free space on ' + ExtractFileDrive(ExpandConstant('{autopf}')) + ' ' + GB(FreeMB) +
    ' (' + GB(NeededMB) + ' needed)');

  SiteLabel := AddLabel(Top + ScaleY(10), 'School or site ID (optional)');
  SiteIdEdit := TNewEdit.Create(StartPage);
  SiteIdEdit.Parent := StartPage.Surface;
  SiteIdEdit.Top := SiteLabel.Top + SiteLabel.Height + ScaleY(4);
  SiteIdEdit.Width := ScaleX(220);
  SiteIdEdit.MaxLength := 40;
  SiteIdEdit.Text := ExpandConstant('{param:SITEID|' + GetPreviousData('SiteId', '') + '}');

  Note := AddLabel(SiteIdEdit.Top + SiteIdEdit.Height + ScaleY(18),
    'Test build {#AppVersion} ({#BuildId}), for internal testing. When it finishes, the AI Tutor opens by itself.');
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = StartPage.ID then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
end;

function ValidSiteId(Value: String): Boolean;
var
  I: Integer;
  C: Char;
begin
  Result := True;
  for I := 1 to Length(Value) do
  begin
    C := Value[I];
    if not (((C >= 'A') and (C <= 'Z')) or ((C >= 'a') and (C <= 'z')) or
            ((C >= '0') and (C <= '9')) or (C = '-') or (C = '_')) then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID <> StartPage.ID then
    Exit;
  SiteIdEdit.Text := Trim(SiteIdEdit.Text);
  if not ValidSiteId(SiteIdEdit.Text) then
  begin
    SuppressibleMsgBox('A school or site ID can use only letters, digits, - and _.', mbError, MB_OK, IDOK);
    Result := False;
  end
  else if (FreeMB >= 0) and (FreeMB < NeededMB) then
  begin
    SuppressibleMsgBox('The AI Tutor needs ' + GB(NeededMB) + ' free on drive ' +
      ExtractFileDrive(ExpandConstant('{autopf}')) + ', and this laptop has ' + GB(FreeMB) +
      '. Free some space, then run Setup again.', mbError, MB_OK, IDOK);
    Result := False;
  end
  else if (RamMB > 0) and (RamMB < RecommendedRamMB) then
    Result := SuppressibleMsgBox('This laptop has ' + GB(RamMB) + ' of memory. The AI Tutor ' +
      'needs 8 GB and will be very slow, or fail, with less.' + #13#10#13#10 + 'Install anyway?',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDYES) = IDYES;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'SiteId', SiteIdEdit.Text);
end;

{ True when this laptop's Visual C++ runtime is missing or older than the bundled one, which
  torch, onnxruntime and pymupdf need. }
function VCRedistNeeded: Boolean;
var
  Key: String;
  Installed, Major, Minor, Bld, Rbld: Cardinal;
  Bundled: Int64;
begin
  Result := True;
  Key := 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';
  if RegQueryDWordValue(HKLM64, Key, 'Installed', Installed) and (Installed = 1) and
     RegQueryDWordValue(HKLM64, Key, 'Major', Major) and
     RegQueryDWordValue(HKLM64, Key, 'Minor', Minor) and
     RegQueryDWordValue(HKLM64, Key, 'Bld', Bld) and
     RegQueryDWordValue(HKLM64, Key, 'Rbld', Rbld) and
     StrToVersion('{#VCRedistVersion}', Bundled) then
    Result := ComparePackedVersion(PackVersionComponents(Major, Minor, Bld, Rbld), Bundled) < 0;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  App: String;
begin
  App := ExpandConstant('{app}');
  if CurStep = ssPostInstall then
  begin
    WizardForm.ProgressGauge.Style := npbstMarquee;
    if VCRedistNeeded then
    begin
      WizardForm.StatusLabel.Caption := 'Installing the Microsoft Visual C++ runtime...';
      Exec(ExpandConstant('{tmp}\vc_redist.x64.exe'), '/install /quiet /norestart', '',
        SW_HIDE, ewWaitUntilTerminated, ResultCode);
      Log('vc_redist.x64.exe exit code ' + IntToStr(ResultCode));
    end;
    SaveStringToFile(App + '\config\device.json',
      '{"site_id": "' + SiteIdEdit.Text + '"}' + #13#10, False);

    WizardForm.StatusLabel.Caption := 'Checking that the AI Tutor runs. This can take a minute...';
    CheckPassed := Exec(App + '\python\python.exe',
      AddQuotes(App + '\launcher\aitutor_launcher.py') + ' --check', App, SW_HIDE,
      ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
    Log('install check exit code ' + IntToStr(ResultCode));
    if not CheckPassed then
      SuppressibleMsgBox('The AI Tutor was installed, but its check failed, so it may not ' +
        'start.' + #13#10#13#10 + 'Send this file to support: ' +
        ExpandConstant('{commonappdata}') + '\AITutor\logs\launcher.log', mbError, MB_OK, IDOK);
  end
  else if (CurStep = ssDone) and CheckPassed and not WizardSilent then
    { As the student who started Setup, not as the administrator it elevated to. }
    ExecAsOriginalUser(App + '\python\pythonw.exe',
      AddQuotes(App + '\launcher\aitutor_launcher.py'), App, SW_SHOWNORMAL, ewNoWait, ResultCode);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox('Also delete the books students added, their chat history and the logs?' + #13#10#13#10 +
      'Keep them if the AI Tutor will be installed again.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{commonappdata}\AITutor'), True, True, True);
end;
