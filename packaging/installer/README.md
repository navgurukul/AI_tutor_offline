# Windows test installer

Builds `AITutor-Setup-<version>-<commit>.exe` and the `.bin` file beside it. Together they
install the whole AI Tutor on a Windows 10 or 11 laptop that has no internet. The installer
carries Python, Ollama, the chat model, E5, the speech models, the built UI and a textbook
library.

This is a **test build** for internal testing on the reference laptop. It is unsigned, and the
start-up is handled by an interim launcher until `AITutor.exe` (architecture 12) exists.

It comes in two variants:

| Variant | Download | For |
|---|---|---|
| **Full** | about 2.9 GB | Any laptop. Carries its own Ollama and chat model. |
| **Lite** (`…-lite.exe`) | about 0.6 GB: Ollama, the chat model and E5 left out | A laptop that already has an Ollama with `qwen3.5:2b-q4_K_M`, such as the earlier AI Tutor (the POC), and a copy of E5. Setup finds them, or you browse to them, and refuses to install while any is missing. |

Both install **beside** the POC, in their own folders and with their own "AI Tutor (test build)"
shortcuts, and never change the POC's files, shortcuts or data.

## Build it

**On GitHub (recommended).** Push a tag that starts with `installer-`, from any branch:

```bash
git tag installer-0.1.0-test6
git push origin installer-0.1.0-test6
```

The **Windows installer** workflow (`.github/workflows/windows-installer.yml`) builds the payload
once on a Windows runner, compiles both variants from it with Inno Setup, and uploads each as
its own artifact: `AITutor-Setup-<tag>-full` and `AITutor-Setup-<tag>-lite`, each holding an
`.exe` and its `.bin`. A first run downloads about 5 GB; later runs reuse the cached
downloads. Once the workflow is on the default branch, you can also start it from the Actions tab.

To download an installer, open the run's page, choose **Summary** in the left sidebar, and click
the variant you need under **Artifacts**. GitHub serves artifacts slowly, so expect a long download.

**By hand.** The payload builds on macOS, Linux or Windows; only the compile needs Windows. Its optional
`model-export` dependency group is used to turn the pinned speech case-restoration weights into
ONNX; PyTorch is not included in the bundled runtime.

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
`/DPayloadMB`. Add `/DLite` for the lite variant, with `/DPayloadMB` reduced by the size of
`ollama\` and `models\ollama\`. Every download is checked against `packaging/pins/` and
`backend/uv.lock`, and the build stops on any mismatch.

**The textbook library** is too big for git, so it is a release file of this repository,
pinned in `packaging/pins/content.json`. The build downloads it with `gh`, so a build by hand
needs `gh auth login` first. To ship a new library:

1. Build it with the development app, which keeps it in `backend/data/user-library.db`, and stop
   the backend.
2. Copy it with SQLite's backup, then on the copy run `VACUUM` and `PRAGMA journal_mode=DELETE`,
   so the `.db` file is the whole library.
3. Zip the copy, upload the zip as a new release (`gh release create library-<date> <zip>
   --prerelease`), and update the size, SHA-256 and counts in `content.json`.

## Test it on the laptop

1. Copy **both** files, the `.exe` and the `.bin`, into one folder on the laptop.
2. Turn off Wi-Fi, so the test proves the app works offline.
3. Double-click the `.exe`. Windows SmartScreen warns about an unknown publisher, because the
   build is unsigned. Choose **More info → Run anyway**, then accept the administrator prompt.
4. **Lite only:** the first screen shows the three things lite reuses, and whether Setup found
   each one. Choose **Browse…** for any marked "!", then **Next**:

   | What | Where Setup looks first | Browse to |
   |---|---|---|
   | Ollama program | `C:\Program Files\AITutor\runtime\ollama\ollama.exe` (the POC's) | `ollama.exe` |
   | Ollama model folder | `C:\Program Files\AITutor\runtime\models\ollama` (the POC's) | The folder with `manifests` and `blobs` that holds `qwen3.5:2b-q4_K_M` |
   | E5 embedding model | `C:\Program Files\AITutor-Test\models\embeddings\e5-small` (any earlier test build) | An `e5-small` folder, for example copied from another laptop's test build |

   Pick an Ollama together with the model folder **it** uses: a newer Ollama tries to upgrade an
   older one's folder, and fails on a read-only one. Setup remembers the Ollama paths for the next
   install. It copies E5 into the test build's folder, so a copy on a USB stick can be removed
   afterwards, and it checks that the copy is the same E5 model the build uses.
5. The next screen shows the laptop's memory and free disk, and the textbook library. A laptop
   with no library gets this build's. One that has a library keeps it, unless you tick
   **Replace the textbook library on this laptop**, which also replaces any books added there.
   Enter a school or site ID if you have one, then choose **Install**.
6. Setup copies the files (about 3.8 GB for full, 1.9 GB for lite), installs the Microsoft
   Visual C++ runtime if the laptop needs it, and checks that Python and Ollama run. This takes a
   few minutes.
7. The AI Tutor opens by itself in a Chrome or Edge window. A small "Starting…" window shows
   first; the first start can take a minute or more on a slow laptop.

Closing the AI Tutor window stops everything and frees the memory. Open it again with
**AI Tutor (test build)** on the desktop or in the Start menu. **AI Tutor (test build) Logs** in
the Start menu opens the log viewer.

The POC and the test build use the same ports, so only one can run at a time. The POC keeps
running after its window closes: close its console window, or restart the laptop, before
starting the test build.

For IT, Setup also installs without any screens:

```powershell
AITutor-Setup-0.1.0-<commit>.exe /VERYSILENT /SUPPRESSMSGBOXES /SITEID=MH-PUNE-042
```

A silent lite install takes the paths as `/OLLAMAEXE=`, `/OLLAMAMODELS=` and `/E5DIR=`, and stops
if any is missing; Setup's log in `%TEMP%` says which. `/LIBRARY=replace` replaces a library the
laptop already has.

### Putting another textbook library on the laptop

Setup installs the library the build carries (step 5). To use a different one, built on another
machine:

1. Close the AI Tutor window, and wait until `python.exe` and `ollama.exe` are gone from Task
   Manager.
2. In `C:\ProgramData\AITutor-Test\data\`, delete `user-library.db-wal` and
   `user-library.db-shm` if they are there. Builds before this one were killed rather than
   stopped, which left these files behind, and SQLite reads a new `user-library.db` through a
   leftover `-wal` file as an empty library, without any error.
3. Copy the library in as `user-library.db`, replacing the old one. It replaces any books students
   added on this laptop.
4. Start the AI Tutor. The `library.opened` line in `backend.log` names the file and counts its
   books and passages per grade and subject. It is a warning when the library is empty.

Each question's `rag.searched` line lists the distances of the nearest passages. An empty list
means the library has nothing for that grade and subject. Distances that are all above
`max_distance` mean the passages were found but judged too far from the question.

### What to send back

Note the version the AI Tutor shows under **Start Asking** and at the bottom of the chat sidebar,
such as `Version 0.1.0+e612ab0`: the part after `+` is the commit the build was made from. Zip
`C:\ProgramData\AITutor-Test\logs`, and Setup's own log from `%TEMP%\Setup Log *.txt`:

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
| `C:\Program Files\AITutor-Test\` | `python\` (CPython 3.12 and every wheel), `ollama\` (CPU only; not in lite), `models\` (lite has no chat model, and copies E5 from the folder chosen at install), `web\`, `profiles\`, `launcher\`, `config\`. Read-only to students. |
| `C:\ProgramData\AITutor-Test\` | `data\` (the student library, `user-library.db`, and the students' profiles and chats, `tutor.db`), `logs\`, `cache\`. Writable by every user. |
| `%LOCALAPPDATA%\AITutor-Test\Browser` | The app window's own Chrome or Edge profile, per Windows user |

Setup writes `config\launcher.json` with the data folder and which Ollama and model folder to
use: the bundled ones, or for lite the ones on its first screen, by default the POC's
`runtime\ollama\ollama.exe` and `runtime\models\ollama`. Ollama always runs on the model folder
it wrote itself: a newer Ollama would try to upgrade the folder, which is read-only in Program
Files.

The launcher, `launcher\aitutor_launcher.py`, runs on the bundled `pythonw.exe`, so no console
window appears. It does the following:
- starts Ollama on port 11435 and tutor-api on 8756, inside a Windows Job Object, so neither can
  outlive it
- restarts either one once if it crashes
- opens Chrome, or Edge if Chrome is missing, in app mode
- stops everything when that window closes: it asks tutor-api to stop through
  `POST /internal/shutdown`, with a token made for that start, so the backend closes its
  databases; after 10 seconds, or if the request fails, it stops it by force

`aitutor_launcher.py --check` is the install check that Setup runs.

Uninstalling removes `Program Files\AITutor-Test` and asks whether to delete the students' books,
profiles, history and logs in `ProgramData\AITutor-Test`. It keeps them by default, and never
touches the POC.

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
  backend about 1.35 GB (E5 and the speech models). On an 8 GB laptop this is the number
  to watch (risk R-1).
- **Lite runs whichever Ollama it was given**, usually the POC's 0.32.15, while every other test
  of this backend used 0.40.0. If it misbehaves, the full variant is the comparison. Uninstalling
  that Ollama, or moving its model folder, breaks a lite install: install lite again and browse
  to the new place.
- **Licences are not cleared (D-3).** The Piper voice and espeak-ng (GPL-3.0) ship inside the
  build. This is for internal testing only, not for distribution to schools.
