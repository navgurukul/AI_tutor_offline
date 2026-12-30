; MITRA: the Windows installer. Needs Inno Setup 6.6 or later.
;
; It installs for the signed-in Windows user only, and never asks for administrator rights: the
; program goes in %LOCALAPPDATA%\Programs\AITutor-Test, and the students' data, the logs and the
; models in %LOCALAPPDATA%\AITutor-Test. It carries the program and the textbook library, not the
; models: MITRA downloads those (about 2.5 GB) the first time it starts, and carries on
; where it stopped if the download is interrupted (launcher\aitutor_models.py).
;
; One screen: what this laptop has, an optional school ID, and Install. Setup then copies the
; program, checks that the bundled Python and Ollama really run, and opens MITRA. A script
; can run it with no screens at all, and no UAC prompt:
;   AITutor-Setup-<version>-<commit>.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS
;     [/SITEID=MH-PUNE-042] [/DOWNLOADMODELS=yes] [/LOG=C:\path\setup.log]
; /DOWNLOADMODELS=yes starts the model download in the background once Setup is done. The exit
; code is 0 when the install and its check passed, 9 when the check failed, and Inno's own
; otherwise (1 to 8).
;
; It installs beside the earlier AI Tutor (the POC), which owns C:\Program Files\AITutor,
; C:\ProgramData\AITutor and the "AI Tutor" shortcuts, and never touches them. /DLite builds the
; lite variant: no Ollama or chat model of its own. It uses the POC's, or wherever the tester
; browses to, and copies in an E5 it finds rather than downloading it.
;
; Build the payload first (backend/tools/payload/build_payload.py), then, on Windows:
;   ISCC.exe /DPayload=C:\src\build\payload /DAppVersion=0.1.0 /DBuildId=1d64d1c /DPayloadMB=600 AITutor.iss
; .github/workflows/installers.yml does both. Keep this file ASCII: ISCC reads it as ANSI,
; and never start a line with # unless it is a preprocessor directive.

#ifndef Payload
  #define Payload "..\..\build\payload"
#endif
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef BuildId
  #define BuildId "local"
#endif
#ifndef PayloadMB
  #define PayloadMB "1000"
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
; registers itself under its computer name and gets its own token, without asking anything.
; Left empty, the laptop never registers and the tutor answers with Ollama only.
#ifndef LlmGateway
  #define LlmGateway ""
#endif
; The prod prompt version a release was built with (#79, /DPromptMinVersion=9 from the Installers
; workflow on a release tag). Empty for a test build: the app then gets the live version.
#ifndef PromptMinVersion
  #define PromptMinVersion ""
#endif
; Where the updater asks for new versions (#149): supabase/functions/tutor-release, such as
; https://<project-ref>.supabase.co/functions/v1/tutor-release, from the repository variable
; AITUTOR_UPDATE_ENDPOINT. Left empty, this install never updates itself.
#ifndef UpdateEndpoint
  #define UpdateEndpoint ""
#endif
; Which releases the feed offers this install: prod (a release tag on main) or dev (every other
; build), from the Installers workflow's release job. Updates keep it: config\ is never replaced.
#ifndef UpdateChannel
  #define UpdateChannel "dev"
#endif
; Each version of MITRA has its own folder, app-<version>, beside the runtime-<id> folder (packages
; and Ollama) it needs (#149). The shortcuts run start\aitutor_start.py, which opens the version
; current.json names. config\layout.ini, which the payload build writes, names the runtime.
#define LayoutIni Payload + "\config\layout.ini"
#if !FileExists(LayoutIni)
  #error The payload has no config\layout.ini. Build the payload again.
#endif
#define RuntimeDir ReadIni(LayoutIni, "layout", "runtime", "")
#if RuntimeDir == ""
  #error config\layout.ini names no runtime folder.
#endif
; What the first start downloads, from config\models.ini, which the payload build writes.
#define ModelsIni Payload + "\config\models.ini"
#if !FileExists(ModelsIni)
  #error The payload has no config\models.ini. Build the payload first.
#endif
#ifdef Lite
  #define ModelsMB ReadIni(ModelsIni, "download", "lite_mb", "0")
#else
  #define ModelsMB ReadIni(ModelsIni, "download", "all_mb", "0")
#endif
; The E5 files a lite install copies from the folder the tester picks. Must match embedding_model
; in packaging/pins/runtime.json, sorted; the payload build checks.
#define E5Files "config.json|model.onnx|tokenizer.json"
#define E5ModelSize ReadIni(ModelsIni, "e5", "model_onnx_size", "0")
; The textbook library (packaging/pins/content.json), when the payload has one.
#if FileExists(Payload + "\library\user-library.db")
  #define Library
  #define LibraryBooks ReadIni(Payload + "\library\library.ini", "library", "books", "")
  #define LibraryGrades ReadIni(Payload + "\library\library.ini", "library", "grades", "")
#endif

#define InstallName "AITutor-Test"
; What students see. InstallName, and so the folders, stays, so upgrades keep their data.
#define ShortcutName "MITRA"
#define AppTitle "MITRA: My Interactive Tutor, Runs Anywhere"
#ifdef Lite
  #define DisplayName AppTitle + " (lite)"
  #define VariantSuffix "-lite"
#else
  #define DisplayName AppTitle
  #define VariantSuffix ""
#endif

[Setup]
; Not the earlier, per-machine test builds' AppId: those were installed by an administrator, and
; a student cannot replace or remove them.
AppId={{2C10CE7B-4E18-4501-9596-3664A3B52DC1}
AppName={#DisplayName}
AppVersion={#AppVersion}
AppVerName={#DisplayName} {#AppVersion} ({#BuildId})
DefaultDirName={userpf}\{#InstallName}
; Always %LOCALAPPDATA%\Programs, which every user can write to: no administrator rights, ever.
PrivilegesRequired=lowest
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern dynamic windows11
WizardSmallImageFile=wizard-small-55.bmp,wizard-small-69.bmp,wizard-small-83.bmp,wizard-small-110.bmp
WizardImageAlphaFormat=premultiplied
SetupIconFile=aitutor.ico
UninstallDisplayIcon={app}\start\aitutor.ico
UninstallDisplayName={#DisplayName}
SetupLogging=yes
OutputDir={#OutputDir}
OutputBaseFilename=AITutor-Setup-{#AppVersion}-{#BuildId}{#VariantSuffix}
; No models inside, so everything compresses well, into one .exe.
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=no

[Dirs]
; Everything MITRA writes: the students' books, profiles and chats, the logs, and the
; models the first start downloads. Kept when the program is replaced or removed.
Name: "{localappdata}\{#InstallName}"; Flags: uninsneveruninstall
Name: "{localappdata}\{#InstallName}\data"; Flags: uninsneveruninstall
Name: "{localappdata}\{#InstallName}\logs"; Flags: uninsneveruninstall
Name: "{localappdata}\{#InstallName}\models"; Flags: uninsneveruninstall
; online.json: the laptop's token for the online model, which the launcher may finish getting.
Name: "{localappdata}\{#InstallName}\config"; Flags: uninsneveruninstall

[InstallDelete]
; The shortcuts builds before MITRA made: Setup makes its own, under the new name.
Type: files; Name: "{autoprograms}\AI Tutor (test build).lnk"
Type: files; Name: "{autoprograms}\AI Tutor (test build) Logs.lnk"
Type: files; Name: "{autodesktop}\AI Tutor (test build).lnk"
; An upgrade replaces the program whole, so no file from an older build lingers: the flat
; layout of builds before #149, and every version and runtime folder, updates' included.
; The students' data, models and online.json are in {localappdata}, and stay. launcher\ comes
; back with one file, which hands taskbar and Start pins made before #149 to the starter.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\ollama"
Type: filesandordirs; Name: "{app}\web"
Type: filesandordirs; Name: "{app}\profiles"
Type: filesandordirs; Name: "{app}\launcher"
Type: filesandordirs; Name: "{app}\config"
Type: filesandordirs; Name: "{app}\start"
Type: filesandordirs; Name: "{app}\app-*"
Type: filesandordirs; Name: "{app}\runtime-*"
Type: files; Name: "{app}\current.json"
#ifdef Library
; A new library must not meet the old one's -wal file: SQLite would replay it over the new file
; and read the library as empty.
Type: files; Name: "{localappdata}\{#InstallName}\data\user-library.db-wal"; Check: InstallLibrary
Type: files; Name: "{localappdata}\{#InstallName}\data\user-library.db-shm"; Check: InstallLibrary
#endif

[Files]
; models\ and redist\ only ever appear in a payload folder an older build left behind.
#ifdef Lite
Source: "{#Payload}\*"; Excludes: "\library\*,\models\*,\redist\*,\{#RuntimeDir}\ollama\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs
#else
Source: "{#Payload}\*"; Excludes: "\library\*,\models\*,\redist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs
#endif
#ifdef Library
; Where students' own books live, and kept on uninstall like them.
Source: "{#Payload}\library\user-library.db"; DestDir: "{localappdata}\{#InstallName}\data"; Flags: ignoreversion uninsneveruninstall; Check: InstallLibrary
#endif

[Icons]
Name: "{autoprograms}\{#ShortcutName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\start\aitutor_start.py"""; WorkingDir: "{app}"; IconFilename: "{app}\start\aitutor.ico"; Comment: "Ask questions about your textbooks, offline"
Name: "{autodesktop}\{#ShortcutName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\start\aitutor_start.py"""; WorkingDir: "{app}"; IconFilename: "{app}\start\aitutor.ico"; Comment: "Ask questions about your textbooks, offline"
Name: "{autoprograms}\{#ShortcutName} Logs"; Filename: "{app}\python\python.exe"; Parameters: """{app}\start\aitutor_start.py"" -m ai_tutor.api.telemetry.viewer --log-dir ""{localappdata}\{#InstallName}\logs"""; WorkingDir: "{app}"; IconFilename: "{app}\start\aitutor.ico"; Comment: "Open MITRA's logs, for support"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\{#InstallName}\cache"

[Code]
const
  RecommendedRamMB = 7400;  { an "8 GB" laptop shows Windows about 7.7 GB }
  DataRoomMB = 1024;        { room for students' books, history and logs }
  CheckFailedExitCode = 9;  { Inno uses 1 to 8 }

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

{ Where everything MITRA writes lives, the models it downloads among it. }
function DataDir: String;
begin
  Result := ExpandConstant('{localappdata}\{#InstallName}');
end;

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

{ The program and the models both go in the user's profile, so its drive is the one to check. }
function GetFreeMB: Int64;
var
  Free, Total: Int64;
begin
  if GetSpaceOnDisk64(ExtractFileDrive(DataDir), Free, Total) then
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

{ A line to read rather than a check: a blue "i" in place of the tick. }
function AddNotice(Top: Integer; Text: String): Integer;
var
  Mark, Line: TNewStaticText;
begin
  Mark := AddLabel(StartPage, Top, 'i');
  Mark.Width := ScaleX(16);
  Mark.Font.Style := [fsBold];
  Mark.Font.Color := $C06000;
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

{ Setup replaces its own folder, so the Ollama a lite install uses cannot live there. }
function InsideApp(Path: String): Boolean;
begin
  Result := Pos(Lowercase(AddBackslash(ExpandConstant('{userpf}\{#InstallName}'))),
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

{ Every pinned E5 file, and model of exactly the pinned size, so a different model is not used. }
function E5Problem(Dir: String): String;
var
  Names: TArrayOfString;
  I, Size: Integer;
begin
  Dir := Clean(Dir);
  Result := '';
  if not DirExists(Dir) then
  begin
    Result := 'Not found';
    Exit;
  end;
  Names := StringSplit('{#E5Files}', ['|'], stExcludeEmpty);
  for I := 0 to GetArrayLength(Names) - 1 do
    if not FileExists(Dir + '\' + Names[I]) then
    begin
      Result := 'No ' + Names[I] + ' here';
      Exit;
    end;
  if not FileSize(Dir + '\model.onnx', Size) or (Size <> {#E5ModelSize}) then
    Result := 'A different E5 model';
end;

{ Where MITRA looks for E5, and so where Setup copies the tester's. }
function E5Target: String;
begin
  Result := DataDir + '\models\embeddings\e5-small';
end;

{ An earlier install's E5: this user's, or a per-machine test build's. }
function DefaultE5Dir: String;
begin
  Result := E5Target;
  if E5Problem(Result) <> '' then
    Result := ExpandConstant('{commonpf}\{#InstallName}\models\embeddings\e5-small');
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

{ E5 is never missing for good: without a usable copy, the first start downloads it. }
procedure ShowE5(Problem: String);
begin
  ShowFound(E5DirMark, E5DirNote, Problem);
  if Problem <> '' then
  begin
    E5DirMark.Caption := #$2193;
    E5DirMark.Font.Color := $808080;
    E5DirNote.Caption := Problem + '. MITRA downloads it the first time it starts.';
  end;
end;

procedure PathChanged(Sender: TObject);
begin
  ShowFound(OllamaExeMark, OllamaExeNote, OllamaExeProblem(OllamaExeEdit.Text));
  ShowFound(OllamaModelsMark, OllamaModelsNote, ChatModelProblem(OllamaModelsEdit.Text));
  ShowE5(E5Problem(E5DirEdit.Text));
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

{ The lite install's first page. The defaults are the POC's Ollama and models, which a student
  can read and run but not change, and an earlier install's E5; /OLLAMAEXE=, /OLLAMAMODELS= and
  /E5DIR= set them on the command line. }
procedure CreatePathsPage;
var
  Top: Integer;
  OllamaExeButton, OllamaModelsButton, E5DirButton: TNewButton;
begin
  PathsPage := CreateCustomPage(wpWelcome, 'Use what is already on this laptop',
    'The lite installer brings no Ollama or chat model of its own. Setup uses the ones on ' +
    'this laptop: browse to any it did not find.');
  Top := AddPathRow(0, 'Ollama program (ollama.exe)',
    ParamOr('OLLAMAEXE', GetPreviousData('OllamaExe',
      ExpandConstant('{commonpf}\AITutor\runtime\ollama\ollama.exe'))),
    OllamaExeEdit, OllamaExeButton, OllamaExeMark, OllamaExeNote);
  Top := AddPathRow(Top, 'The model folder that Ollama uses, with {#ChatModelName}:{#ChatModelTag}',
    ParamOr('OLLAMAMODELS', GetPreviousData('OllamaModels',
      ExpandConstant('{commonpf}\AITutor\runtime\models\ollama'))),
    OllamaModelsEdit, OllamaModelsButton, OllamaModelsMark, OllamaModelsNote);
  Top := AddPathRow(Top, 'E5 embedding model (multilingual-e5-small), optional',
    ParamOr('E5DIR', DefaultE5Dir),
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

{ Copies the tester's E5 to where MITRA looks for it. The first start checks each file's
  SHA-256 and keeps it, so it is not downloaded; a copy cut short is downloaded instead. }
procedure CopyE5;
var
  Names: TArrayOfString;
  I: Integer;
  FromDir: String;
begin
  FromDir := Clean(E5DirEdit.Text);
  if (E5Problem(FromDir) <> '') or SamePath(FromDir, E5Target) then
    Exit;
  WizardForm.StatusLabel.Caption := 'Copying the E5 embedding model...';
  ForceDirectories(E5Target);
  Names := StringSplit('{#E5Files}', ['|'], stExcludeEmpty);
  for I := 0 to GetArrayLength(Names) - 1 do
    if not CopyFile(FromDir + '\' + Names[I], E5Target + '\' + Names[I], False) then
      Log('Could not copy ' + FromDir + '\' + Names[I]);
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
  LibraryFound := FileExists(DataDir + '\data\user-library.db');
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
  Heading, SiteLabel, Note: TNewStaticText;
begin
  RamMB := GetRamMB;
  FreeMB := GetFreeMB;
  NeededMB := {#PayloadMB} + {#ModelsMB} + DataRoomMB;

  AfterID := wpWelcome;
#ifdef Lite
  CreatePathsPage;
  AfterID := PathsPage.ID;
#endif
#if LlmGateway != ""
  StartPage := CreateCustomPage(AfterID, 'Install {#DisplayName}',
    'Ask questions about your textbooks, by voice or text. After its first start, the AI ' +
    'Tutor works without internet, and answers better when it has internet.');
#else
  StartPage := CreateCustomPage(AfterID, 'Install {#DisplayName}',
    'Ask questions about your textbooks, by voice or text. Everything runs on this laptop: ' +
    'after its first start, MITRA works without internet.');
#endif

  Heading := AddLabel(StartPage, 0, 'This laptop');
  Heading.Font.Style := [fsBold];
  Top := Heading.Height + ScaleY(8);
  Top := AddCheck(Top, True, '64-bit Windows 10 or 11');
  Top := AddCheck(Top, (RamMB = 0) or (RamMB >= RecommendedRamMB),
    'Memory: ' + GB(RamMB) + ' (8 GB needed)');
  Top := AddCheck(Top, (FreeMB < 0) or (FreeMB >= NeededMB),
    'Free space on ' + ExtractFileDrive(DataDir) + ' ' + GB(FreeMB) +
    ' (' + GB(NeededMB) + ' needed, with the models)');
#ifdef Library
  Top := AddLibraryChoice(Top);
#endif
  Top := AddCheck(Top, True, 'AI models: ' + GB({#ModelsMB}) + ' to download, once, the first ' +
    'time MITRA starts. It needs internet then, and carries on if it is interrupted.');
#if LlmGateway != ""
  { Privacy: say before installing where questions go when there is internet (D2). }
  Top := AddNotice(Top, 'Online answers: when this laptop has internet, students'' questions, ' +
    'with the textbook passages they need, go through NavGurukul''s server to DeepSeek, an AI ' +
    'service. Without internet, MITRA answers on this laptop.');
#endif

  SiteLabel := AddLabel(StartPage, Top + ScaleY(10), 'School or site ID (optional)');
  SiteIdEdit := TNewEdit.Create(StartPage);
  SiteIdEdit.Parent := StartPage.Surface;
  SiteIdEdit.Top := SiteLabel.Top + SiteLabel.Height + ScaleY(4);
  SiteIdEdit.Width := ScaleX(220);
  SiteIdEdit.MaxLength := 40;
  SiteIdEdit.Text := ExpandConstant('{param:SITEID|' + GetPreviousData('SiteId', '') + '}');
  Note := AddLabel(StartPage, SiteIdEdit.Top + SiteIdEdit.Height + ScaleY(18),
    'Version {#AppVersion} ({#BuildId}). It installs for this Windows ' +
    'user only, beside the earlier AI Tutor, and leaves that unchanged. When Setup finishes, ' +
    'MITRA opens by itself.');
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
      PathLine('Ollama model folder', ChatModelProblem(OllamaModelsEdit.Text));
    if Missing <> '' then
    begin
      Log('Lite install is missing:' + #13#10 + Missing);
      SuppressibleMsgBox('Setup cannot find everything the lite installer needs:' + #13#10#13#10 +
        Missing + #13#10 + 'Browse to each one, or use the online installer, which brings its own.',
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
    SuppressibleMsgBox('MITRA and its models need ' + GB(NeededMB) + ' free on drive ' +
      ExtractFileDrive(DataDir) + ', and this laptop has ' + GB(FreeMB) +
      '. Free some space, then run Setup again.', mbError, MB_OK, IDOK);
    Result := False;
  end
  else if (RamMB > 0) and (RamMB < RecommendedRamMB) then
    Result := SuppressibleMsgBox('This laptop has ' + GB(RamMB) + ' of memory. MITRA ' +
      'needs 8 GB and will be very slow, or fail, with less.' + #13#10#13#10 + 'Install anyway?',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDYES) = IDYES;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'SiteId', SiteIdEdit.Text);
#ifdef Lite
  SetPreviousData(PreviousDataKey, 'OllamaExe', Clean(OllamaExeEdit.Text));
  SetPreviousData(PreviousDataKey, 'OllamaModels', Clean(OllamaModelsEdit.Text));
#endif
end;

function JsonString(Value: String): String;
begin
  StringChangeEx(Value, '\', '\\', True);
  StringChangeEx(Value, '"', '\"', True);
  Result := '"' + Value + '"';
end;

{ config\launcher.json tells the launcher this install's name, data folder, which Ollama and
  model folder to use (its own, where the first start downloads the chat model, or, for a lite
  install, the ones on the first page, whose chat model is never downloaded), the online
  model's gateway, and where the updater asks for new versions. Its own Ollama is never named:
  the launcher finds it in the runtime folder of the version it runs, which an update may change. }
procedure WriteLauncherConfig(App: String);
var
  OllamaExeLine, OllamaModels, ChatModel: String;
begin
#ifdef Lite
  OllamaExeLine := '  "ollama_exe": ' + JsonString(Clean(OllamaExeEdit.Text)) + ',' + #13#10;
  OllamaModels := Clean(OllamaModelsEdit.Text);
  ChatModel := 'external';
#else
  OllamaExeLine := '';
  OllamaModels := DataDir + '\models\ollama';
  ChatModel := 'download';
#endif
  SaveStringToFile(App + '\config\launcher.json', '{' + #13#10 +
    '  "name": "{#InstallName}",' + #13#10 +
    '  "data_dir": ' + JsonString(DataDir) + ',' + #13#10 +
    OllamaExeLine +
    '  "ollama_models": ' + JsonString(OllamaModels) + ',' + #13#10 +
    '  "chat_model": "' + ChatModel + '",' + #13#10 +
#if PromptMinVersion != ""
    '  "prompt_min_version": {#PromptMinVersion},' + #13#10 +
#endif
    '  "llm_gateway": ' + JsonString('{#LlmGateway}') + ',' + #13#10 +
    '  "update_endpoint": ' + JsonString('{#UpdateEndpoint}') + ',' + #13#10 +
    '  "update_channel": ' + JsonString('{#UpdateChannel}') + #13#10 + '}' + #13#10, False);
end;

{ What the shortcuts run: the starter, which opens the version current.json names. }
function Starter(App: String): String;
begin
  Result := AddQuotes(App + '\start\aitutor_start.py');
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
#ifdef Lite
    CopyE5;
#endif
    SaveStringToFile(App + '\config\device.json',
      '{"site_id": "' + SiteIdEdit.Text + '"}' + #13#10, False);
    WriteLauncherConfig(App);
#if LlmGateway != ""
    { Registers under the computer's name and id; nobody is asked anything. }
    WizardForm.StatusLabel.Caption := 'Setting up online answers...';
    Exec(App + '\python\python.exe', Starter(App) +
      ' --enroll', App, SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Log('register exit code ' + IntToStr(ResultCode));
#endif

    WizardForm.StatusLabel.Caption := 'Checking that MITRA runs. This can take a minute...';
    CheckPassed := Exec(App + '\python\python.exe',
      Starter(App) + ' --check', App, SW_HIDE,
      ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
    Log('install check exit code ' + IntToStr(ResultCode));
    if not CheckPassed then
      SuppressibleMsgBox('MITRA was installed, but its check failed, so it may not ' +
        'start.' + #13#10#13#10 + 'Send this file to support: ' +
        DataDir + '\logs\launcher.log', mbError, MB_OK, IDOK);
  end
  else if (CurStep = ssDone) and CheckPassed then
  begin
    if not WizardSilent then
      { MITRA downloads its models itself, with a window that shows how far it got. }
      ExecAsOriginalUser(App + '\python\pythonw.exe',
        Starter(App), App, SW_SHOWNORMAL, ewNoWait, ResultCode)
    else if CompareText(ExpandConstant('{param:DOWNLOADMODELS|no}'), 'yes') = 0 then
    begin
      { In the background, so the first start finds the models in place. Setup does not wait:
        logs\models.log, and download-status.json in the models folder, say how it goes. }
      Log('starting the model download in the background');
      Exec(App + '\python\pythonw.exe', Starter(App) +
        ' --download-models', App, SW_HIDE, ewNoWait, ResultCode);
    end;
  end;
end;

{ A script that runs Setup silently learns from the exit code that the install check failed. }
function GetCustomSetupExitCode: Integer;
begin
  Result := 0;
  if not CheckPassed then
    Result := CheckFailedExitCode;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    if MsgBox('Also delete the books students added, their profiles and chat history, the logs, ' +
      'and the downloaded AI models?' + #13#10#13#10 +
      'Keep them if MITRA will be installed again: it then needs no download.',
      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{localappdata}\{#InstallName}'), True, True, True);
end;
