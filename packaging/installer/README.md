# Windows test installer

Builds `AITutor-Setup-<version>-<commit>.exe` and the `.bin` file beside it. Together they
install the whole AI Tutor on a Windows 10 or 11 laptop that has no internet. The installer
carries Python, Ollama, the chat model, E5, the speech models and the built UI.

This is a **test build** for internal testing on the reference laptop. It is unsigned, and the
start-up is handled by an interim launcher until `AITutor.exe` (architecture 12) exists.

## Build it

**On GitHub (recommended).** Push a tag that starts with `installer-`, from any branch:

```bash
git tag installer-0.1.0-test1
git push origin installer-0.1.0-test1
```

The **Windows installer** workflow (`.github/workflows/windows-installer.yml`) builds the payload
on a Windows runner, compiles the installer with Inno Setup and uploads both files as the run's
artifact `AITutor-Setup-<tag>`. A first run downloads about 5 GB; later runs reuse the cached
downloads. Once the workflow is on the default branch, you can also start it from the Actions tab.

**By hand.** The payload builds on macOS, Linux or Windows; only the compile needs Windows.

```bash
# needs uv, pnpm and the network
python3 backend/tools/payload/build_payload.py --out build/payload
# reuse the chat model you already pulled instead of downloading 1.9 GB:
python3 backend/tools/payload/build_payload.py --out build/payload --ollama-store ~/.ollama/models
```

Then, on Windows, with [Inno Setup 6.6 or later](https://jrsoftware.org/isdl.php) (the pinned
version is in `packaging/pins/runtime.json`):

```powershell
ISCC.exe /DPayload=C:\src\build\payload /DAppVersion=0.1.0 /DBuildId=local /DPayloadMB=3800 packaging\installer\AITutor.iss
```

`build/payload/config/build.json` holds the values for `/DAppVersion`, `/DBuildId` and
`/DPayloadMB`. Every download is checked against `packaging/pins/` and `backend/uv.lock`, and the
build stops on any mismatch.

## Test it on the laptop

1. Copy **both** files, the `.exe` and the `.bin`, into one folder on the laptop.
2. Turn off Wi-Fi, so the test proves the app works offline.
3. Double-click the `.exe`. Windows SmartScreen warns about an unknown publisher, because the
   build is unsigned. Choose **More info → Run anyway**, then accept the administrator prompt.
4. The one screen shows the laptop's memory and free disk. Enter a school or site ID if you have
   one, then choose **Install**.
5. Setup copies about 3.8 GB, installs the Microsoft Visual C++ runtime if the laptop needs it,
   and checks that the bundled Python and Ollama run. This takes a few minutes.
6. The AI Tutor opens by itself in a Chrome or Edge window. A small "Starting…" window shows
   first; the first start can take a minute or more on a slow laptop.

Closing the AI Tutor window stops everything and frees the memory. Open it again from the
desktop or Start menu. **AI Tutor Logs** in the Start menu opens the log viewer.

For IT, Setup also installs without any screens:

```powershell
AITutor-Setup-0.1.0-<commit>.exe /VERYSILENT /SUPPRESSMSGBOXES /SITEID=MH-PUNE-042
```

### What to send back

Zip `C:\ProgramData\AITutor\logs`, and Setup's own log from `%TEMP%\Setup Log *.txt`:

| File | What it holds |
|---|---|
| `launcher.log` | Start, stop, restarts, the install check |
| `backend.log`, `turns-backend.csv` | The backend's events and per-turn timings |
| `backend.stdio.log` (and `.1`) | Errors from before logging starts, and from a crash |
| `ollama.log` | Model loads and memory |

The logs never contain students' questions in a packaged build.

## What it installs

| Where | What |
|---|---|
| `C:\Program Files\AITutor\` | `python\` (CPython 3.12 and every wheel), `ollama\` (CPU only), `models\`, `web\`, `profiles\`, `launcher\`, `config\`. Read-only to students. |
| `C:\ProgramData\AITutor\` | `data\` (the student library), `logs\`, `cache\`. Writable by every user. |
| `%LOCALAPPDATA%\AITutor\Browser` | The app window's own Chrome or Edge profile, per Windows user |

The launcher, `launcher\aitutor_launcher.py`, runs on the bundled `pythonw.exe`, so no console
window appears. It does the following:
- starts Ollama on port 11435 and tutor-api on 8756, inside a Windows Job Object, so neither can
  outlive it
- restarts either one once if it crashes
- opens Chrome, or Edge if Chrome is missing, in app mode
- stops everything when that window closes

`aitutor_launcher.py --check` is the install check that Setup runs.

Uninstalling removes Program Files and asks whether to delete the students' books, history and
logs. It keeps them by default.

## Known limits of this test build

- **Unsigned.** SmartScreen warns, and a school image with AppLocker publisher rules may block
  it. Code signing is decision D-8.
- **Interim launcher.** There is no tray icon, idle shutdown or updater. The browser window's
  lifetime is the app's lifetime. `AITutor.exe` (12) replaces this launcher.
- **No app or content updates.** A new build is installed over the old one, which keeps the
  students' data. Unlike 08 §2, the app code lives in Program Files, because nothing updates it
  in place yet.
- **Memory.** On a Mac the full stack used about 3.7 GB after a few questions: the chat model's
  runner about 2.3 GB (including the 671 MB vision projector the chat does not need) and the
  backend about 1.35 GB (torch, E5 and the speech models). On an 8 GB laptop this is the number
  to watch (risk R-1).
- **Licences are not cleared (D-3).** The Piper voice and espeak-ng (GPL-3.0) ship inside the
  build. This is for internal testing only, not for distribution to schools.
