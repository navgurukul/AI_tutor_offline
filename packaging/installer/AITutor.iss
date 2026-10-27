; AI Tutor: the Windows installer for test builds. Needs Inno Setup 6.6 or later.
;
; One screen: what this laptop has, an optional school ID, and Install. Setup then copies the
; payload to Program Files, installs the Microsoft Visual C++ runtime if the laptop's is older,
; checks that the bundled Python and Ollama really run, and opens the AI Tutor as the signed-in
; user (never as the administrator who ran Setup).
;
; Test builds install beside the earlier AI Tutor (the POC), which owns C:\Program Files\AITutor,
; C:\ProgramData\AITutor and the "AI Tutor" shortcuts, and never touch them. /DLite builds the
; lite variant: no Ollama, chat model or E5 of its own. It uses the ones already on the laptop,
; at the POC's paths and an earlier test build's, or wherever the tester browses to.
;
; Build the payload first (backend/tools/payload/build_payload.py), then, on Windows:
;   ISCC.exe /DPayload=C:\src\build\payload /DAppVersion=0.1.0 /DBuildId=1d64d1c /DPayloadMB=3800 AITutor.iss
; .github/workflows/windows-installer.yml does both. Keep this file ASCII: ISCC reads it as ANSI,
; and never start a line with # unless it is a preprocessor directive.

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
; The chat model the profile names; a lite install looks for it in the POC's model folder.
#ifndef ChatModelName
  #define ChatModelName "qwen3.5"
#endif
#ifndef ChatModelTag
  #define ChatModelTag "2b-q4_K_M"
#endif
; The online model's gateway (supabase/functions, which holds the DeepSeek key), such as
; https://<project-ref>.supabase.co/functions/v1. Public: no token is built in. Each laptop
; registers under the name typed into Setup and gets its own token. Left empty, Setup asks for
; no name and the tutor answers with Ollama only.
#ifndef LlmGateway
  #define LlmGateway ""
#endif
; Must match vc_redist in packaging/pins/runtime.json; the payload build checks.
#define VCRedistVersion "14.44.35211.0"
; The E5 files a lite install copies from the folder the tester picks. Must match embedding_model
; in packaging/pins/runtime.json, sorted; the payload build checks.
#define E5Files "config.json|model.onnx|tokenizer.json"
#ifdef Lite
  #define E5ModelSize FileSize(Payload + "\models\embeddings\e5-small\model.onnx")
  #if E5ModelSize <= 0
    #error The payload has no E5 model to check a tester's copy against. Build the payload first.
  #endif
#endif
; The textbook library (packaging/pins/content.json), when the payload has one.
#if FileExists(Payload + "\library\user-library.db")
  #define Library
  #define LibraryBooks ReadIni(Payload + "\library\library.ini", "library", "books", "")
  #define LibraryGrades ReadIni(Payload + "\library\library.ini", "library", "grades", "")
#endif

#define InstallName "AITutor-Test"
#define ShortcutName "AI Tutor (test build)"
#ifdef Lite
  #define DisplayName "AI Tutor (test build, lite)"
  #define VariantSuffix "-lite"
#else
  #define DisplayName "AI Tutor (test build)"
  #define VariantSuffix ""
#endif

[Setup]
AppId={{6E3B2D8A-4C1F-4B7E-A5D2-9F0C8E1B7A34}
AppName={#DisplayName}
AppVersion={#AppVersion}
AppVerName={#DisplayName} {#AppVersion} ({#BuildId})
DefaultDirName={autopf}\{#InstallName}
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
UninstallDisplayName={#DisplayName}
SetupLogging=yes
OutputDir={#OutputDir}
OutputBaseFilename=AITutor-Setup-{#AppVersion}-{#BuildId}{#VariantSuffix}
; The models barely compress, so they are stored; the rest, mostly Python, compresses well.
Compression=lzma2/fast
SolidCompression=no
LZMAUseSeparateProcess=yes
; Up to 4 GB: a small Setup .exe and one .bin beside it, which keeps the .exe quick to start
; and signable. Testers copy both files.
DiskSpanning=yes
DiskSliceSize=max
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no

[Dirs]
; Everything a student's session writes, writable by every user of the laptop (08 section 2).
Name: "{commonappdata}\{#InstallName}"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{commonappdata}\{#InstallName}\data"; Permissions: users-modify; Flags: uninsneveruninstall
Name: "{commonappdata}\{#InstallName}\logs"; Permissions: users-modify; Flags: uninsneveruninstall
; online.json: the laptop's token for the online model, which the launcher may finish getting.
Name: "{commonappdata}\{#InstallName}\config"; Permissions: users-modify; Flags: uninsneveruninstall
#ifndef Lite
; Ollama 0.40 needs this folder to exist; it cannot create it in a read-only Program Files.
Name: "{app}\models\ollama\manifests-v2"
#endif

[InstallDelete]
; An upgrade replaces the app whole, so no file from an older build lingers.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\ollama"
#ifdef Lite
; Except an earlier build's E5, when this install reuses it where it is.
Type: filesandordirs; Name: "{app}\models\ollama"
Type: filesandordirs; Name: "{app}\models\stt"
Type: filesandordirs; Name: "{app}\models\tts"
Type: filesandordirs; Name: "{app}\models\embeddings"; Check: not E5InPlace
#else
Type: filesandordirs; Name: "{app}\models"
#endif
Type: filesandordirs; Name: "{app}\web"
Type: filesandordirs; Name: "{app}\profiles"
Type: filesandordirs; Name: "{app}\launcher"
#ifdef Library
; A new library must not meet the old one's -wal file: SQLite would replay it over the new file
; and read the library as empty.
Type: files; Name: "{commonappdata}\{#InstallName}\data\user-library.db-wal"; Check: InstallLibrary
Type: files; Name: "{commonappdata}\{#InstallName}\data\user-library.db-shm"; Check: InstallLibrary
#endif

[Files]
#ifdef Lite
Source: "{#Payload}\*"; Excludes: "\redist\*,\models\*,\ollama\*,\library\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs
Source: "{#Payload}\models\*"; Excludes: "\ollama\*,\embeddings\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs nocompression
#else
Source: "{#Payload}\*"; Excludes: "\redist\*,\models\*,\library\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs
Source: "{#Payload}\models\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs nocompression
#endif
Source: "{#Payload}\redist\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: ignoreversion; Check: VCRedistNeeded
#ifdef Library
; Where students' own books live, and kept on uninstall like them.
Source: "{#Payload}\library\user-library.db"; DestDir: "{commonappdata}\{#InstallName}\data"; Flags: ignoreversion uninsneveruninstall; Check: InstallLibrary
#endif

[Icons]
Name: "{autoprograms}\{#ShortcutName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\aitutor_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\launcher\aitutor.ico"; Comment: "Ask questions about your textbooks, offline"
Name: "{autodesktop}\{#ShortcutName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\launcher\aitutor_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\launcher\aitutor.ico"; Comment: "Ask questions about your textbooks, offline"
Name: "{autoprograms}\{#ShortcutName} Logs"; Filename: "{app}\python\python.exe"; Parameters: "-m ai_tutor.api.telemetry.viewer --log-dir ""{commonappdata}\{#InstallName}\logs"""; WorkingDir: "{app}"; IconFilename: "{app}\launcher\aitutor.ico"; Comment: "Open the AI Tutor's logs, for support"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{commonappdata}\{#InstallName}\cache"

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
  SiteIdEdit, LaptopNameEdit: TNewEdit;
  RamMB, FreeMB, NeededMB: Int64;
  CheckPassed: Boolean;
#ifdef Library
  LibraryFound: Boolean;
  ReplaceLibraryCheck: TNewCheckBox;
#endif
#ifdef Lite
  PathsPage: TWizardPage;
  OllamaExeEdit, OllamaModelsEdit, E5DirEdit: TNewEdit;
  OllamaExeMark, OllamaModelsMark, E5DirMark: TNewStaticText;
  OllamaExeNote, OllamaModelsNote, E5DirNote: TNewStaticText;
#endif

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

function AddLabel(Page: TWizardPage; Top: Integer; Caption: String): TNewStaticText;
begin
  Result := TNewStaticText.Create(Page);
  Result.Parent := Page.Surface;
  Result.Top := Top;
  Result.Left := 0;
  Result.Width := Page.SurfaceWidth;
  Result.WordWrap := True;
  Result.Caption := Caption;
end;

{ One line of the laptop check: a green tick, or an orange "!" when it falls short. }
function AddCheck(Top: Integer; Ok: Boolean; Text: String): Integer;
var
  Mark, Line: TNewStaticText;
begin
  Mark := AddLabel(StartPage, Top, '');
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
  Line := AddLabel(StartPage, Top, Text);
  Line.Left := ScaleX(20);
  Line.Width := StartPage.SurfaceWidth - ScaleX(20);
  Result := Top + Line.Height + ScaleY(6);
end;

#ifdef Lite
{ A path as typed or pasted: no quotes, outer spaces or trailing backslash. }
function Clean(Path: String): String;
begin
  Result := RemoveBackslashUnlessRoot(RemoveQuotes(Trim(Path)));
end;

function SamePath(A, B: String): Boolean;
begin
  Result := CompareText(Clean(A), Clean(B)) = 0;
end;

{ Setup replaces the test build's own folder, so the Ollama a lite install uses cannot live there. }
function InsideApp(Path: String): Boolean;
begin
  Result := Pos(Lowercase(AddBackslash(ExpandConstant('{autopf}\{#InstallName}'))),
    Lowercase(AddBackslash(Clean(Path)))) = 1;
end;

function ParamOr(Name, Default: String): String;
begin
  Result := ExpandConstant('{param:' + Name + '}');
  if Result = '' then
    Result := Default;
end;

{ Each check returns '' when the path is usable, or what is wrong, short enough for one line. }
function OllamaExeProblem(Path: String): String;
begin
  Path := Clean(Path);
  Result := '';
  if (CompareText(ExtractFileName(Path), 'ollama.exe') <> 0) or not FileExists(Path) then
    Result := 'Not found. Browse to ollama.exe.'
  else if InsideApp(Path) then
    Result := 'Setup replaces this folder. Choose the earlier AI Tutor''s.';
end;

function ChatModelProblem(Dir: String): String;
begin
  Dir := Clean(Dir);
  Result := '';
  if not FileExists(Dir + '\manifests\registry.ollama.ai\library\{#ChatModelName}\{#ChatModelTag}') and
     not FileExists(Dir + '\manifests-v2\ollama.com\library\{#ChatModelName}\{#ChatModelTag}') then
    Result := 'No {#ChatModelName}:{#ChatModelTag} here. Browse to the folder with "manifests".'
  else if InsideApp(Dir) then
    Result := 'Setup replaces this folder. Choose the earlier AI Tutor''s.';
end;

{ Every pinned E5 file, and model of exactly the bundled size, so a different model is refused. }
function E5Problem(Dir: String): String;
var
  Names: TArrayOfString;
  I, Size: Integer;
begin
  Dir := Clean(Dir);
  Result := '';
  if not DirExists(Dir) then
  begin
    Result := 'Not found. Browse to e5-small, from a test build or a copy.';
    Exit;
  end;
  Names := StringSplit('{#E5Files}', ['|'], stExcludeEmpty);
  for I := 0 to GetArrayLength(Names) - 1 do
    if not FileExists(Dir + '\' + Names[I]) then
    begin
      Result := 'No ' + Names[I] + ' here. Browse to the e5-small folder.';
      Exit;
    end;
  if not FileSize(Dir + '\model.onnx', Size) or (Size <> {#E5ModelSize}) then
    Result := 'A different E5 model. Browse to multilingual-e5-small.';
end;

{ True when the E5 to use is an earlier test build's, already where this install puts it. }
function E5InPlace: Boolean;
begin
  Result := SamePath(E5DirEdit.Text, ExpandConstant('{app}\models\embeddings\e5-small'));
end;

procedure ShowFound(Mark, Note: TNewStaticText; Problem: String);
begin
  if Problem = '' then
  begin
    Mark.Caption := #$2713;
    Mark.Font.Color := $3C8C2E;
    Note.Caption := 'Found';
  end
  else
  begin
    Mark.Caption := '!';
    Mark.Font.Color := $0066E0;
    Note.Caption := Problem;
  end;
end;

procedure PathChanged(Sender: TObject);
begin
  ShowFound(OllamaExeMark, OllamaExeNote, OllamaExeProblem(OllamaExeEdit.Text));
  ShowFound(OllamaModelsMark, OllamaModelsNote, ChatModelProblem(OllamaModelsEdit.Text));
  ShowFound(E5DirMark, E5DirNote, E5Problem(E5DirEdit.Text));
end;

procedure OllamaExeBrowse(Sender: TObject);
var
  FileName: String;
begin
  FileName := Clean(OllamaExeEdit.Text);
  if GetOpenFileName('Find ollama.exe', FileName, ExtractFileDir(FileName),
       'Ollama (ollama.exe)|ollama.exe|Programs (*.exe)|*.exe', 'exe') then
    OllamaExeEdit.Text := FileName;
end;

procedure OllamaModelsBrowse(Sender: TObject);
var
  Dir: String;
begin
  Dir := Clean(OllamaModelsEdit.Text);
  if BrowseForFolder('Choose the model folder this Ollama uses itself: the one that holds ' +
       '"manifests" and "blobs".', Dir, False) then
    OllamaModelsEdit.Text := Dir;
end;

procedure E5DirBrowse(Sender: TObject);
var
  Dir: String;
begin
  Dir := Clean(E5DirEdit.Text);
  if BrowseForFolder('Choose the e5-small folder: the one that holds model.onnx.', Dir,
       False) then
    E5DirEdit.Text := Dir;
end;

{ One thing a lite install reuses: what it is, its path with a Browse button, and whether Setup
  found it. Returns where the next row starts. }
function AddPathRow(Top: Integer; Caption, Path: String; var Edit: TNewEdit;
  var Button: TNewButton; var Mark, Note: TNewStaticText): Integer;
var
  Heading: TNewStaticText;
begin
  Heading := AddLabel(PathsPage, Top, Caption);
  Button := TNewButton.Create(PathsPage);
  Button.Parent := PathsPage.Surface;
  Button.Width := ScaleX(80);
  Button.Height := ScaleY(23);
  Button.Left := PathsPage.SurfaceWidth - Button.Width;
  Button.Top := Heading.Top + Heading.Height + ScaleY(3);
  Button.Caption := SetupMessage(msgButtonWizardBrowse);
  Edit := TNewEdit.Create(PathsPage);
  Edit.Parent := PathsPage.Surface;
  Edit.Left := 0;
  Edit.Top := Button.Top + ScaleY(1);
  Edit.Width := Button.Left - ScaleX(8);
  Edit.Text := Path;
  Edit.OnChange := @PathChanged;
  Mark := AddLabel(PathsPage, Edit.Top + Edit.Height + ScaleY(3), '');
  Mark.Width := ScaleX(16);
  Mark.Font.Style := [fsBold];
  Note := AddLabel(PathsPage, Mark.Top, 'Found');
  Note.Left := ScaleX(20);
  Note.Width := PathsPage.SurfaceWidth - ScaleX(20);
  Result := Note.Top + Note.Height + ScaleY(10);
end;

{ The lite install's first page. The defaults are the POC's Ollama and models, and the E5 an
  earlier test build left; /OLLAMAEXE=, /OLLAMAMODELS= and /E5DIR= set them on the command line. }
procedure CreatePathsPage;
var
  Top: Integer;
  OllamaExeButton, OllamaModelsButton, E5DirButton: TNewButton;
begin
  PathsPage := CreateCustomPage(wpWelcome, 'Use what is already on this laptop',
    'The lite installer brings no Ollama, chat model or E5 of its own. Setup uses the ones on ' +
    'this laptop: browse to any it did not find.');
  Top := AddPathRow(0, 'Ollama program (ollama.exe)',
    ParamOr('OLLAMAEXE', GetPreviousData('OllamaExe',
      ExpandConstant('{autopf}\AITutor\runtime\ollama\ollama.exe'))),
    OllamaExeEdit, OllamaExeButton, OllamaExeMark, OllamaExeNote);
  Top := AddPathRow(Top, 'The model folder that Ollama uses, with {#ChatModelName}:{#ChatModelTag}',
    ParamOr('OLLAMAMODELS', GetPreviousData('OllamaModels',
      ExpandConstant('{autopf}\AITutor\runtime\models\ollama'))),
    OllamaModelsEdit, OllamaModelsButton, OllamaModelsMark, OllamaModelsNote);
  Top := AddPathRow(Top, 'E5 embedding model (multilingual-e5-small)',
    ParamOr('E5DIR', ExpandConstant('{autopf}\{#InstallName}\models\embeddings\e5-small')),
    E5DirEdit, E5DirButton, E5DirMark, E5DirNote);
  OllamaExeButton.OnClick := @OllamaExeBrowse;
  OllamaModelsButton.OnClick := @OllamaModelsBrowse;
  E5DirButton.OnClick := @E5DirBrowse;
  PathChanged(nil);
end;

function PathLine(Name, Problem: String): String;
begin
  Result := '';
  if Problem <> '' then
    Result := Name + ': ' + Problem + #13#10;
end;

{ Copies the E5 files from the folder the tester picked, unless it is an earlier test build's,
  already in place. }
procedure CopyE5(App: String);
var
  Names: TArrayOfString;
  I: Integer;
  FromDir, ToDir: String;
begin
  FromDir := Clean(E5DirEdit.Text);
  ToDir := App + '\models\embeddings\e5-small';
  if SamePath(FromDir, ToDir) then
    Exit;
  WizardForm.StatusLabel.Caption := 'Copying the E5 embedding model...';
  Names := StringSplit('{#E5Files}', ['|'], stExcludeEmpty);
  for I := 0 to GetArrayLength(Names) - 1 do
  begin
    ForceDirectories(ExtractFileDir(ToDir + '\' + Names[I]));
    if not CopyFile(FromDir + '\' + Names[I], ToDir + '\' + Names[I], False) then
      Log('Could not copy ' + FromDir + '\' + Names[I]);
  end;
end;
#endif

#ifdef Library
{ A laptop without a library gets this build's. One that has a library keeps it, with any books
  students added, unless the tester ticks Replace, or a silent install passes /LIBRARY=replace. }
function InstallLibrary: Boolean;
begin
  if LibraryFound then
    Result := ReplaceLibraryCheck.Checked
  else
    Result := True;
end;

{ The library line on the first screen: what this build brings, or the choice to replace. }
function AddLibraryChoice(Top: Integer): Integer;
var
  Note: TNewStaticText;
begin
  LibraryFound := FileExists(ExpandConstant('{commonappdata}\{#InstallName}\data\user-library.db'));
  if not LibraryFound then
  begin
    Result := AddCheck(Top, True, 'Textbook library: {#LibraryBooks} books for classes {#LibraryGrades}');
    Exit;
  end;
  ReplaceLibraryCheck := TNewCheckBox.Create(StartPage);
  ReplaceLibraryCheck.Parent := StartPage.Surface;
  ReplaceLibraryCheck.Top := Top;
  ReplaceLibraryCheck.Width := StartPage.SurfaceWidth;
  ReplaceLibraryCheck.Caption := 'Replace the textbook library on this laptop with this build''s';
  ReplaceLibraryCheck.Checked := CompareText(ExpandConstant('{param:LIBRARY|keep}'), 'replace') = 0;
  Note := AddLabel(StartPage, ReplaceLibraryCheck.Top + ReplaceLibraryCheck.Height + ScaleY(2),
    '{#LibraryBooks} books for classes {#LibraryGrades}. Books added on this laptop are lost.');
  Note.Left := ScaleX(20);
  Note.Width := StartPage.SurfaceWidth - ScaleX(20);
  Result := Note.Top + Note.Height + ScaleY(6);
end;
#endif

procedure InitializeWizard;
var
  Top, AfterID: Integer;
  Heading, SiteLabel, NameLabel, Note: TNewStaticText;
begin
  RamMB := GetRamMB;
  FreeMB := GetFreeMB;
  NeededMB := {#PayloadMB} + DataRoomMB;

  AfterID := wpWelcome;
#ifdef Lite
  CreatePathsPage;
  AfterID := PathsPage.ID;
#endif
  StartPage := CreateCustomPage(AfterID, 'Install {#DisplayName}',
    'Ask questions about your textbooks, by voice or text. Everything runs on this laptop; nothing goes over the internet.');

  Heading := AddLabel(StartPage, 0, 'This laptop');
  Heading.Font.Style := [fsBold];
  Top := Heading.Height + ScaleY(8);
  Top := AddCheck(Top, True, '64-bit Windows 10 or 11');
  Top := AddCheck(Top, (RamMB = 0) or (RamMB >= RecommendedRamMB),
    'Memory: ' + GB(RamMB) + ' (8 GB needed)');
  Top := AddCheck(Top, (FreeMB < 0) or (FreeMB >= NeededMB),
    'Free space on ' + ExtractFileDrive(ExpandConstant('{autopf}')) + ' ' + GB(FreeMB) +
    ' (' + GB(NeededMB) + ' needed)');
#ifdef Library
  Top := AddLibraryChoice(Top);
#endif

  SiteLabel := AddLabel(StartPage, Top + ScaleY(10), 'School or site ID (optional)');
  SiteIdEdit := TNewEdit.Create(StartPage);
  SiteIdEdit.Parent := StartPage.Surface;
  SiteIdEdit.Top := SiteLabel.Top + SiteLabel.Height + ScaleY(4);
  SiteIdEdit.Width := ScaleX(220);
  SiteIdEdit.MaxLength := 40;
  SiteIdEdit.Text := ExpandConstant('{param:SITEID|' + GetPreviousData('SiteId', '') + '}');
  Top := SiteIdEdit.Top + SiteIdEdit.Height;

  { The name the laptop registers under for online answers, and shows under in usage reports. }
  LaptopNameEdit := TNewEdit.Create(StartPage);
#if LlmGateway != ""
  NameLabel := AddLabel(StartPage, Top + ScaleY(10), 'Laptop name (for online answers)');
  LaptopNameEdit.Parent := StartPage.Surface;
  LaptopNameEdit.Top := NameLabel.Top + NameLabel.Height + ScaleY(4);
  LaptopNameEdit.Width := ScaleX(220);
  LaptopNameEdit.MaxLength := 100;
  LaptopNameEdit.Text := ExpandConstant('{param:LAPTOPNAME|' +
    GetPreviousData('LaptopName', GetComputerNameString) + '}');
  Top := LaptopNameEdit.Top + LaptopNameEdit.Height;
#endif

  Note := AddLabel(StartPage, Top + ScaleY(18),
    'Test build {#AppVersion} ({#BuildId}), for internal testing. It installs beside the earlier ' +
    'AI Tutor and leaves it unchanged. When Setup finishes, the AI Tutor opens by itself.');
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
#ifdef Lite
var
  Missing: String;
#endif
begin
  Result := True;
#ifdef Lite
  { Also called on a silent install, which then stops here when something is missing. }
  if CurPageID = PathsPage.ID then
  begin
    Missing := PathLine('Ollama program', OllamaExeProblem(OllamaExeEdit.Text)) +
      PathLine('Ollama model folder', ChatModelProblem(OllamaModelsEdit.Text)) +
      PathLine('E5 embedding model', E5Problem(E5DirEdit.Text));
    if Missing <> '' then
    begin
      Log('Lite install is missing:' + #13#10 + Missing);
      SuppressibleMsgBox('Setup cannot find everything the lite installer needs:' + #13#10#13#10 +
        Missing + #13#10 + 'Browse to each one, or use the full installer, which brings its own.',
        mbError, MB_OK, IDOK);
      Result := False;
    end;
    Exit;
  end;
#endif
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
  SetPreviousData(PreviousDataKey, 'LaptopName', Trim(LaptopNameEdit.Text));
#ifdef Lite
  SetPreviousData(PreviousDataKey, 'OllamaExe', Clean(OllamaExeEdit.Text));
  SetPreviousData(PreviousDataKey, 'OllamaModels', Clean(OllamaModelsEdit.Text));
#endif
end;

{ True when this laptop's Visual C++ runtime is missing or older than the bundled one, which
  onnxruntime and pymupdf need. }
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

function JsonString(Value: String): String;
begin
  StringChangeEx(Value, '\', '\\', True);
  StringChangeEx(Value, '"', '\"', True);
  Result := '"' + Value + '"';
end;

{ config\launcher.json tells the launcher this install's name, data folder, which Ollama and
  model folder to use (its own, or, for a lite install, the ones on the first page), and the
  online model's gateway and token. }
procedure WriteLauncherConfig(App: String);
var
  OllamaExe, OllamaModels: String;
begin
#ifdef Lite
  OllamaExe := Clean(OllamaExeEdit.Text);
  OllamaModels := Clean(OllamaModelsEdit.Text);
#else
  OllamaExe := App + '\ollama\ollama.exe';
  OllamaModels := App + '\models\ollama';
#endif
  SaveStringToFile(App + '\config\launcher.json', '{' + #13#10 +
    '  "name": "{#InstallName}",' + #13#10 +
    '  "data_dir": ' + JsonString(ExpandConstant('{commonappdata}\{#InstallName}')) + ',' + #13#10 +
    '  "ollama_exe": ' + JsonString(OllamaExe) + ',' + #13#10 +
    '  "ollama_models": ' + JsonString(OllamaModels) + ',' + #13#10 +
    '  "llm_gateway": ' + JsonString('{#LlmGateway}') + #13#10 + '}' + #13#10, False);
end;

{ The name this laptop registers under for online answers: what was typed, or the computer's. }
function LaptopName: String;
begin
  Result := Trim(LaptopNameEdit.Text);
  StringChangeEx(Result, '"', '', True);
  if Result = '' then
    Result := GetComputerNameString;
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
#ifdef Lite
    CopyE5(App);
#endif
    SaveStringToFile(App + '\config\device.json',
      '{"site_id": "' + SiteIdEdit.Text + '"}' + #13#10, False);
    WriteLauncherConfig(App);
#if LlmGateway != ""
    WizardForm.StatusLabel.Caption := 'Setting up online answers...';
    Exec(App + '\python\python.exe', AddQuotes(App + '\launcher\aitutor_launcher.py') +
      ' --enroll ' + AddQuotes(LaptopName), App, SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Log('register exit code ' + IntToStr(ResultCode));
#endif

    WizardForm.StatusLabel.Caption := 'Checking that the AI Tutor runs. This can take a minute...';
    CheckPassed := Exec(App + '\python\python.exe',
      AddQuotes(App + '\launcher\aitutor_launcher.py') + ' --check', App, SW_HIDE,
      ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
    Log('install check exit code ' + IntToStr(ResultCode));
    if not CheckPassed then
      SuppressibleMsgBox('The AI Tutor was installed, but its check failed, so it may not ' +
        'start.' + #13#10#13#10 + 'Send this file to support: ' +
        ExpandConstant('{commonappdata}\{#InstallName}\logs\launcher.log'), mbError, MB_OK, IDOK);
  end
  else if (CurStep = ssDone) and CheckPassed and not WizardSilent then
    { As the student who started Setup, not as the administrator it elevated to. }
    ExecAsOriginalUser(App + '\python\pythonw.exe',
      AddQuotes(App + '\launcher\aitutor_launcher.py'), App, SW_SHOWNORMAL, ewNoWait, ResultCode);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox('Also delete the books students added, their profiles and chat history, and the logs?' + #13#10#13#10 +
      'Keep them if the AI Tutor will be installed again.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{commonappdata}\{#InstallName}'), True, True, True);
end;
