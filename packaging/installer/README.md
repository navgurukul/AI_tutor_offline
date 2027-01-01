# Windows installer

Builds `AITutor-Setup-<version>-<commit>.exe`, one file, which installs **MITRA: My Interactive Tutor, Runs Anywhere**.

- **No administrator rights.** It installs MITRA for the signed-in Windows user, and never shows a UAC prompt.
- **What it carries:** Python, Ollama, the built UI and a textbook library.
- **What it doesn't carry:** the models. MITRA downloads them, about 2.5 GB, the first time it starts.
- **Interrupted downloads resume.** If the connection drops, or the window is closed, the next attempt carries on where it stopped.
- **Offline afterwards.** Once the models are in place, MITRA works without internet.

It is unsigned, and an interim launcher handles start-up until `AITutor.exe` (architecture 12) exists.

It comes in two variants:

| Variant | Downloads on the first start | For |
|---|---|---|
| **Online** | about 2.5 GB: the chat model, E5 and the speech models | Any laptop with internet for the first start. Carries its own Ollama. |
| **Lite** (`…-lite.exe`) | about 0.7 GB: the speech models, and E5 unless Setup finds a copy | A laptop that already has an Ollama with `qwen3.5:2b-q4_K_M`, such as the earlier AI Tutor (the POC). Setup finds it, or you browse to it, and refuses to install while it is missing. |

Both install **beside** the POC, in their own folders and with their own "MITRA" shortcuts. They never change the POC's files, shortcuts or data.

## Build it

**On GitHub (recommended).** Push a tag that starts with `installer-`, from any branch:

```bash
git tag installer-0.2.0-test1
git push origin installer-0.2.0-test1
```

The **Installers** workflow (`.github/workflows/installers.yml`) builds one platform per tag. A tag without `Mac` builds the Windows installers. A tag with `Mac` or `Mac_Intel` builds a Mac installer instead (see `packaging/macos/README.md`). For Windows it does the following:

1. Tests the model downloader on Windows.
2. Builds the payload once on a Windows runner.
3. Compiles both variants from it with Inno Setup.
4. Uploads each as its own artifact: `AITutor-Setup-<tag>-online` and `AITutor-Setup-<tag>-lite`, each holding one `.exe`.
5. Uploads the app package an update downloads, signed when the secret is set, as `AITutor-app-<tag>-windows`, and attaches a signed one to the tag's GitHub release, where laptops download it (see "Publishing an update").

A first run downloads about 1.5 GB (Python, Ollama and the library); later runs reuse the cached downloads. Once the workflow is on the default branch, you can also start it from the Actions tab and choose the platform there.

To download an installer, open the run's page, choose **Summary** in the left sidebar, and click the variant you need under **Artifacts**.

**By hand.** The payload builds on macOS, Linux or Windows; only the compile needs Windows.

```bash
# needs uv, pnpm and the network
python3 backend/tools/payload/build_payload.py --out build/payload
```

On Windows, the build finds the Visual C++ runtime DLLs in Visual Studio with `vswhere`. Elsewhere, pass `--crt-dir`, a copy of Visual Studio's `VC/Redist/MSVC/<version>/x64/Microsoft.VC143.CRT` folder, or skip that step with `--skip crt manifest` for a payload you only test with.

Then, on Windows, with [Inno Setup 6.6 or later](https://jrsoftware.org/isdl.php) (the pinned version is in `packaging/pins/runtime.json`):

```powershell
ISCC.exe /DPayload=C:\src\build\payload /DAppVersion=0.1.0 /DBuildId=local /DPayloadMB=600 packaging\installer\AITutor.iss
```

`build/payload/app-<version>/config/build.json` holds the values for `/DAppVersion`, `/DBuildId` and `/DPayloadMB` (`build/payload/current.json` names the folder). For the lite variant, add `/DLite` and reduce `/DPayloadMB` by the size of `runtime-<id>\ollama\`. Every download is checked against `packaging/pins/` and `backend/uv.lock`, and the build stops on any mismatch.

**What the laptop downloads** is `app-<version>/config/models.json`. The payload build writes it from the pins:
- each file's address, at the pinned revision or digest
- its size and SHA-256

To make sure a laptop never meets a file it cannot fetch, the build asks every address for its first byte. The build stops if any of these fail:
- the host doesn't answer
- it doesn't honour range requests, which resuming needs
- it holds a file of another size

**The textbook library** is too big for git, so it is a release file of this repository, pinned in `packaging/pins/content.json`. The build downloads it with `gh`, so a build by hand needs `gh auth login` first. The release is internal, so laptops could not download it; that is why the installer carries the library. To ship a new library:

1. Build it with the development app, which keeps it in `backend/data/user-library.db`, and stop the backend.
2. Copy it with SQLite's backup, then on the copy run `VACUUM` and `PRAGMA journal_mode=DELETE`, so the `.db` file is the whole library.
3. Zip the copy, upload the zip as a new release (`gh release create library-<date> <zip> --prerelease`), and update the size, SHA-256 and counts in `content.json`.

## Test it on the laptop

1. Sign in to Windows as a **standard user**, not an administrator, so the test proves Setup needs no admin rights.
2. Copy the `.exe` to the laptop and double-click it. Windows SmartScreen warns about an unknown publisher, because the build is unsigned: choose **More info → Run anyway**. There is no administrator prompt.
3. **Lite only:** the first screen shows what lite reuses, and whether Setup found each one. Choose **Browse…** for any marked "!", then **Next**:

   | What | Where Setup looks first | Browse to |
   |---|---|---|
   | Ollama program | `C:\Program Files\AITutor\runtime\ollama\ollama.exe` (the POC's) | `ollama.exe` |
   | Ollama model folder | `C:\Program Files\AITutor\runtime\models\ollama` (the POC's) | The folder with `manifests` and `blobs` that holds `qwen3.5:2b-q4_K_M` |
   | E5 embedding model (optional) | This user's earlier install, then `C:\Program Files\AITutor-Test\models\embeddings\e5-small` (an earlier, per-machine test build) | An `e5-small` folder, for example on a USB stick |

   - Pick an Ollama together with the model folder **it** uses: a newer Ollama tries to upgrade an older one's folder, and fails on a read-only one.
   - Setup remembers the Ollama paths for the next install.
   - E5 is optional. Setup copies a copy it finds into MITRA's model folder, and the first start checks it and keeps it. Without one, the first start downloads E5 (470 MB).
4. The next screen shows:
   - the laptop's memory
   - its free disk, which must hold the models too
   - the size of the first start's download
   - the textbook library

   A laptop with no library gets this build's. One that has a library keeps it, unless you tick **Replace the textbook library on this laptop**, which also replaces any books added there. Enter a school or site ID if you have one, then choose **Install**.
5. Setup copies the files and checks that Python and Ollama run. This takes a minute or two.
6. MITRA opens by itself, in its Chrome or Edge window.
   - The first time, that window shows **Getting MITRA ready**: how much of the models has arrived, and about how long is left. It needs internet for this.
   - Closing the window keeps what has arrived; the next start carries on from there.
   - If a download attempt fails, the page says it is trying again. If the download stops, it says why (no connection, a busy server, a blocked network, a full disk), with **Try again**.
   - Once the models are in place, the page says MITRA is starting, then becomes the app in the same window. The first start can take a minute or more on a slow laptop.
   - The launcher serves that page itself until tutor-api takes over the address (`launcher\aitutor_setup.py`). Without Chrome or Edge, or when the address is taken, a small window shows the same progress instead.
7. Turn off Wi-Fi, close MITRA and open it again, to prove it works offline.

To test resuming:
1. Turn Wi-Fi off partway through the download.
2. The page says it is trying again, a few times, then offers **Try again**.
3. Turn Wi-Fi back on and choose it. The bar carries on from where it was.

Closing MITRA window stops everything and frees the memory. Open it again with **MITRA** on the desktop or in the Start menu. **MITRA Logs** in the Start menu opens the log viewer.

The POC and MITRA use the same ports, so only one can run at a time. The POC keeps running after its window closes: close its console window, or restart the laptop, before starting MITRA.

## Install from a script

Setup runs with no screens and no UAC prompt, so a deployment script or a scheduled task can install it as the signed-in user, in the background:

```powershell
$setup = Start-Process .\AITutor-Setup-0.2.0-<commit>.exe -Wait -PassThru -ArgumentList `
  '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CLOSEAPPLICATIONS',
  '/LOG=C:\Temp\aitutor-setup.log', '/SITEID=MH-PUNE-042', '/DOWNLOADMODELS=yes'
$setup.ExitCode
```

| Option | What it does |
|---|---|
| `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART` | No screens and no questions. Setup never needs a restart. |
| `/CLOSEAPPLICATIONS` | Closes a running MITRA whose files Setup replaces. |
| `/LOG=<file>` | Setup's log. Without it, Setup writes one to `%TEMP%\Setup Log *.txt` anyway. |
| `/SITEID=<id>` | The school or site ID: letters, digits, `-` and `_`. |
| `/DOWNLOADMODELS=yes` | Once Setup is done, starts the model download in the background, so the first start finds the models in place. Setup does not wait for it. |
| `/LIBRARY=replace` | Replaces a textbook library the laptop already has. |
| `/OLLAMAEXE=`, `/OLLAMAMODELS=`, `/E5DIR=` | **Lite only:** the paths of its first screen. A silent lite install stops if the Ollama paths are wrong, and Setup's log says which. |

Setup's exit codes:

| Code | Meaning |
|---|---|
| 0 | Installed, and its check passed. |
| 9 | Installed, but its check failed: Python or Ollama does not run. `launcher.log` says why. |
| 1 to 8 | Inno Setup's own: Setup could not start, was cancelled, or failed while installing. |

### Downloading the models from a script

The launcher downloads and checks the models with no window when given `--download-models`. Its exit code says how it went:
- It is safe to run again, and to run while a download is going: what is in place is kept.
- An interrupted download carries on where it stopped.
- `python.exe` prints the progress; `pythonw.exe` prints nothing.

```powershell
$app = "$env:LOCALAPPDATA\Programs\AITutor-Test"
& "$app\python\python.exe" "$app\start\aitutor_start.py" --download-models
$LASTEXITCODE
```

| Code | Meaning | What to do |
|---|---|---|
| 0 | Every model is in place and verified. | |
| 10 | The connection failed, dropped or stalled, or the server stayed busy, after 5 tries. | Run it again later. |
| 11 | The network refused the download, or answered with a page of its own. | Sign in to the Wi-Fi, or allow the hosts below. |
| 12 | Not enough free disk. | Free space; the message says how much is needed. |
| 13 | A file arrived but is not the pinned one. It was deleted. | Run it again. If it happens again, report it: the file changed upstream. |
| 14 | Another download into the same folder is running. | Wait for it. |
| 130 | Stopped with Ctrl+C. | Run it again to carry on. |

`aitutor_start.py --check --models` checks the installed program and the models without starting anything (exit code 0 or 1).

While a download runs, `%LOCALAPPDATA%\AITutor-Test\models\download-status.json` says how far it is, for a script that wants to watch it: `state`, `done_bytes`, `total_bytes`, `item`, `attempt`, `trouble`. `logs\models.log` has each file's start, resume point, retries and end.

**Hosts the first start downloads from**, for a school firewall or proxy:

| Host | Serves |
|---|---|
| `huggingface.co`, `*.hf.co` | E5, Canary (speech recognition) and the Piper voice |
| `github.com`, `release-assets.githubusercontent.com` | The Silero voice-activity model |
| `registry.ollama.ai`, `*.r2.cloudflarestorage.com` | The chat model |

The downloads use the proxy set in Windows' Internet Options, and trust the certificates in Windows' certificate store. A proxy configured only by a PAC script (automatic configuration) is not supported: set the proxy explicitly, or set `HTTPS_PROXY` for the user.

### Putting another textbook library on the laptop

Setup installs the library the build carries (step 4). To use a different one, built on another machine:

1. Close MITRA window, and wait until `python.exe` and `ollama.exe` are gone from Task Manager.
2. In `%LOCALAPPDATA%\AITutor-Test\data\`, delete `user-library.db-wal` and `user-library.db-shm` if they are there. SQLite reads a new `user-library.db` through a leftover `-wal` file as an empty library, without any error.
3. Copy the library in as `user-library.db`, replacing the old one. It replaces any books students added on this laptop.
4. Start MITRA. The `library.opened` line in `backend.log` names the file and counts its books and passages per grade and subject. It is a warning when the library is empty.

Each question's `rag.searched` line lists the distances of the nearest passages:
- An empty list means the library has nothing for that grade and subject.
- If every distance is above `max_distance`, the passages were found but judged too far from the question.

### What to send back

Note the version MITRA shows under **Start Asking** and at the bottom of the chat sidebar, such as `Version 0.1.0+e612ab0`: the part after `+` is the commit the build was made from. Zip `%LOCALAPPDATA%\AITutor-Test\logs`, and Setup's own log from `%TEMP%\Setup Log *.txt` (or the `/LOG=` file):

| File | What it holds |
|---|---|
| `launcher.log` | Start, stop, restarts, the install check, and the downloads |
| `models.log` | Each model file's download: where it resumed, retries, and why it stopped |
| `backend.log`, `turns-backend.csv` | The backend's events and per-turn timings |
| `backend.stdio.log` (and `.1`) | Errors from before logging starts, and from a crash |
| `ollama.log` | Model loads and memory |

The logs never contain students' questions in a packaged build.

## What it installs

| Where | What |
|---|---|
| `%LOCALAPPDATA%\Programs\AITutor-Test\` | The program: `python\` (CPython 3.12 and the Visual C++ runtime DLLs), `start\` (the starter the shortcuts run), `runtime-<id>\` (every wheel, and `ollama\`, CPU only, not in lite), `app-<version>\` (the backend, `web\`, `profiles\`, `launcher\` and its `config\`), `current.json` (the version the starter opens), and `config\` (what Setup writes) |
| `%LOCALAPPDATA%\AITutor-Test\` | `data\` (the student library, `user-library.db`, and the students' profiles and chats, `tutor.db`), `logs\`, `cache\`, `models\` (what the first start downloads), and `Browser\` (the app window's own Chrome or Edge profile) |

Everything is per Windows user. Nothing is written to Program Files, ProgramData or HKLM, and nothing is installed system-wide:
- **No vc_redist:** the Visual C++ runtime DLLs that onnxruntime and pymupdf need sit beside `python.exe`, where Windows looks first.
- **Uninstall** is in Settings → Apps, and needs no administrator either.

Setup writes `config\launcher.json`: the data folder, and which Ollama and model folder to use.
- **Online:** its own Ollama, which it does not name: the launcher uses the one in the runtime folder of the version it runs. The chat model is downloaded into `models\ollama`.
- **Lite:** the ones on its first screen, by default the POC's `runtime\ollama\ollama.exe` and `runtime\models\ollama`, and `"chat_model": "external"`, so the chat model is never downloaded.

Ollama always runs on the model folder it wrote itself: a newer Ollama would try to upgrade the folder, which is read-only in the POC's Program Files.

The shortcuts run the starter, `start\aitutor_start.py`, on the bundled `pythonw.exe`, so no console window appears. Each version of MITRA has its own folder (#149): the starter reads `current.json`, which names a version folder and its runtime, and runs that version's launcher, `app-<version>\launcher\aitutor_launcher.py`, in the same process, with the version's packages and its runtime's on the module path. The runtime is the one the version's `config\app.json` names. The backend gets the same folders through `PYTHONPATH`. A broken `current.json`, or a folder it names that is missing, shows an error that says to install MITRA again.

A new version an update put beside the old one is `next` in `current.json`. The starter tries it when the shortcut starts MITRA and no MITRA is running, after copying `tutor.db` to `%LOCALAPPDATA%\AITutor-Test\updates\` before the first try. Once its backend answers and its window is open, it becomes `current`. During a trial `current` never changes. After a failed try (a crash, an error, or no answer within 10 minutes, not counting time spent downloading models), a fresh process opens `current` at once; a later start tries again. Closing the new version before it is ready counts as a try. A second click during a try waits for it to end, so no lesson is started on `current` while the copy is still to be put back; if the new version is still starting after 60 seconds, the second click opens nothing. After two tries, the version is listed in `updates\bad.json` and never tried again. Whatever goes wrong with `next`, `current` opens. However a trial ends short of `current`, `tutor.db` is put back from the copy, and the copy is deleted only once the restored file passes SQLite's integrity check. If it cannot be put back within 30 seconds (a full disk, a file another program holds), the copy stays as `updates\tutor-before-<app>-kept.db`, which the starter never restores or deletes, and the version is given up. `logs\start.log` records `update.trying`, `update.installed`, `update.failed`, `update.rolled_back` and `update.restore_failed`.

A version that was healthy is never restored over, even when `current.json` could not record it then; the next start promotes it.

For support: `updates\tutor-before-<app>-kept.db` is the student's `tutor.db` from just before `<app>` was first tried, kept because putting it back failed (`update.restore_failed` in `logs\start.log` says why) or because the version had already run healthy. The starter never restores or deletes it. If a student lost profiles or chats after such a failure, close MITRA (check that no `pythonw.exe` or `ollama.exe` of MITRA is left in Task Manager), rename `data\tutor.db` to keep it, delete any `data\tutor.db-wal` and `data\tutor.db-shm`, copy the kept file to `data\tutor.db`, and start MITRA. Anything done after that update is lost.

The launcher does the following:
- downloads whatever the models folder lacks (`launcher\aitutor_models.py`):
  - Each file goes to `<file>.part` and is resumed with an HTTP range request.
  - Each is checked against the SHA-256 pinned at build time, and only then moved into place.
  - `.models-state.json` records what is verified, so a later build that pins a different file downloads that file again.
  - A file copied in by hand is checked once and kept.
- starts Ollama on port 11435 and tutor-api on 8756, inside a Windows Job Object, so neither can outlive it
- restarts either one once if it crashes
- opens Chrome, or Edge if Chrome is missing, in app mode
- stops everything when that window closes: it asks tutor-api to stop through `POST /internal/shutdown`, with a token made for that start, so the backend closes its databases; after 10 seconds, or if the request fails, it stops it by force

`aitutor_start.py --check` is the install check that Setup runs. `aitutor_start.py -m <module>` runs one of the version's modules instead, as the Logs shortcut does with the log viewer.

Uninstalling removes the program and asks whether to delete the students' books, profiles, history and logs, and the downloaded models, in `%LOCALAPPDATA%\AITutor-Test`. It keeps them by default, so a reinstall needs no download. It never touches the POC.

## Known limits of this version

- **AppLocker.** A school image whose AppLocker rules allow programs only from Program Files and Windows blocks a per-user install, which runs from `%LOCALAPPDATA%\Programs`. Ollama and Ella install the same way. Such a laptop needs an exception, or a per-machine build, which this one deliberately is not.
- **Per Windows user.** Each Windows account that uses MITRA installs it and downloads the models (2.5 GB) for itself. Most school laptops share one account.
- **Internet once.** The first start needs internet, about 2.5 GB of it. A laptop that will never have internet needs its models copied in: copy another laptop's `%LOCALAPPDATA%\AITutor-Test\models` folder into place before the first start, and MITRA checks each file and downloads nothing.
- **Unsigned.** SmartScreen warns. Code signing is decision D-8.
- **Interim launcher.** There is no tray icon or idle shutdown. The browser window's lifetime is the app's lifetime. `AITutor.exe` (12) replaces this launcher.
- **App updates only.** A new version reaches laptops by itself ("Publishing an update"), or is installed over the old one, which keeps the students' data and the models. A model the new version pins differently downloads before it is offered. A version that needs a new runtime (other packages or Ollama) is not offered yet; it needs a new installer.
- **Memory.** On a Mac the full stack used about 3.7 GB after a few questions:
  - the chat model's runner, about 2.3 GB, including the 671 MB vision projector the chat does not need
  - the backend, about 1.35 GB (E5 and the speech models)

  On an 8 GB laptop this is the number to watch (risk R-1).
- **Lite runs whichever Ollama it was given**, usually the POC's 0.32.15, while every other test of this backend used 0.40.0. If it misbehaves, the online variant is the comparison. Uninstalling that Ollama, or moving its model folder, breaks a lite install: install lite again and browse to the new place.
- **Licences are not cleared (D-3).** The Piper voice and espeak-ng (GPL-3.0) ship inside the build or are downloaded by it. This is for internal testing only, not for distribution to schools.

## Publishing an update

MITRA updates itself to new builds (#149). The laptop asks Supabase's `tutor-release` every 3 hours, downloads the app package it is offered, checks it, and installs it in a folder of its own beside the running version, `app-<version>\`. The profile picker then offers **Update now**; without a click, the new version opens at the next start. A version that fails to start is rolled back.

A laptop installs only a package whose `release.json` is signed with the team's Ed25519 key. It checks the signature with the public key in its own `app-<version>\config\release_key.json`, then the zip's SHA-256 and every file in it. A build made without the public key refuses every update and says why in `launcher.log`.

### Once: the key pair, the secret and the variables

1. Make the key pair, on any computer with the repository:

   ```bash
   uv run --project backend --with cryptography python backend/tools/payload/release_key.py new
   ```

   It prints both halves and saves nothing. Keep the private half only in GitHub. Every installed laptop trusts this key, and only an update can change it.
2. In the repository's **Settings → Secrets and variables → Actions**:

   | Kind | Name | Value |
   |---|---|---|
   | Secret | `AITUTOR_RELEASE_SIGNING_KEY` | The private half |
   | Variable | `AITUTOR_RELEASE_PUBLIC_KEY` | The public half |
   | Variable | `AITUTOR_UPDATE_ENDPOINT` | `https://<project-ref>.supabase.co/functions/v1/tutor-release`. Setup writes it into `config\launcher.json` as `update_endpoint`, beside `update_track`: `prod` for a release tag on main, `dev` for every other build (`supabase/README.md`, "Tracks: dev and prod"). Without it, the installed laptops never ask for updates |
   | Variable (optional) | `AITUTOR_RELEASE_ROLLOUT_PERCENT` | The rollout a release tag's prod rows start at. Default `0` (a person raises it); `100` sends it to every student laptop with no manual step |
   | Variable (optional) | `AITUTOR_DEV_ROLLOUT_PERCENT` | The rollout of a dev tag's rows (`installer-X.Y.Z-devN` on dev). Default `100` |
   | Variable (optional) | `AITUTOR_DEV_BRANCH` | The branch whose tags make dev rows. Default `dev`; another branch only to try the dev track |
   | Variable (optional) | `AITUTOR_PROD_BRANCH` | A branch whose `installer-X.Y.Z` tags try the prod track: prod rows and prod installers, but no prod prompt and a pre-release. Unset: only `main` makes prod |
   | Variable (optional) | `AITUTOR_MIN_SUPPORTED_VERSION` | The oldest installed version an update may replace, such as `1.1.0`. Default `1.0.0`, which allows every version |

3. Set up `tutor-release` and its table once, as `supabase/README.md` ("App updates") describes.
4. Keep the repository **public**. Laptops download the zip from a GitHub release of this repository, which needs no login only on a public repository.

The first build with all three is the one RMS pushes to every laptop. Later builds then reach laptops by themselves.

### Each release

1. **Raise the version** in `backend/pyproject.toml`. A laptop takes only a newer version (1.0.10 is newer than 1.0.9).
2. **Tag it**, as in "Build it": `installer-1.1.0` on `main` for a release, `installer-1.1.0-dev1` on `dev` for the team's laptops. The run fails at once if the commit is not on that branch, the version is not the one in step 1, or a secret or the gateway is not set.
3. **Find the release.** When the run passes, its **publish-update** job attaches the update's files to the GitHub release named after the tag (Releases, on the repository's page). They are also in the run's `AITutor-app-<tag>-windows` artifact:
   - `AITutor-app-<version>-<commit>-windows.zip`: the `app-<version>` folder exactly as installed, with `manifest.json` at its root
   - `release-online.json` and `release-lite.json`, the same zip described for each variant
   - `release-online.json.sig` and `release-lite.json.sig`, the signatures

   No `.sig` files means the secret was not set: a release or dev tag fails, and a test tag shows a warning and makes no release. No laptop would install that package. A failed **Sign the app package** step means the secret is not the public key's pair: fix it before you publish anything.
4. **Copy the zip's address.** The run's summary prints it: `https://github.com/navgurukul/AI_tutor_offline/releases/download/<tag>/AITutor-app-<version>-<commit>-windows.zip`. Check that it downloads from a browser that is not signed in to GitHub.
5. **Add the release in Supabase.** The tag build does it: its `publish-supabase` job adds one row per variant on the tag's track (`supabase/README.md`, "Tracks: dev and prod"). By hand, add them at `rollout_percent = 0`, from the `.json`, its `.sig` and the zip's URL, as `supabase/README.md` ("Adding a release by hand") shows. Paste the files' text as it is: the signature covers every byte, so a changed space makes laptops refuse the release.
6. **Roll it out.** Raise `rollout_percent` step by step (pilot, then 10, 50 and 100), and watch `launcher.log` on the pilot laptops (`update.staged`, `update.apply_requested`). To stop, pause the release or turn updates off in Supabase.

A test tag (`installer-1.1.0-test1`) makes the same files, signed too when the secret is set, as a pre-release. It reaches no laptop until someone adds its row in Supabase. Running the workflow from the Actions tab, without a tag, makes no release.

## Test an update with GitHub builds

This proves the whole path with a small code change: GitHub builds and signs a newer version, the laptop downloads it from the release, installs it beside the old one, and opens it. It needs the key pair from "Once" above, set **before** the build you install: a build made without `AITUTOR_RELEASE_PUBLIC_KEY` has no `release_key.json` and refuses every update. `AITUTOR_UPDATE_ENDPOINT` and Supabase are not needed: the laptop asks a feed it serves itself.

1. **Version A, installed.** Push a test tag from the branch you test, such as `installer-1.0.0-test10`, and install the run's `-online` installer on a Windows laptop (over 1.0.0, to test the upgrade too). Check that `%LOCALAPPDATA%\Programs\AITutor-Test\app-1.0.0\config\release_key.json` exists. Make a profile and ask a question.
2. **Version B, a small change.** On a throwaway branch from the same commit:
   - raise the version in `backend/pyproject.toml`, from `1.0.0` to `1.0.1`;
   - change something you will see, such as the profile picker's heading in `frontend/src/features/profiles/pages/ProfilePickerPage.tsx`, from `Who&rsquo;s Learning Today?` to `Who&rsquo;s Learning Today? (update test)`;
   - change no dependency or model pin: the laptop skips a release that needs another runtime or changes a model file.

   Commit, push the branch, and push a tag such as `installer-1.0.1-test1`. When the run passes, its pre-release on the repository's Releases page holds the zip, `release-online.json` and `release-online.json.sig`, and the run's summary prints the zip's address.
3. **A feed on the laptop.** Download `release-online.json` and `release-online.json.sig` from that pre-release into a new folder, `C:\feed`. Then, in PowerShell, with MITRA's own Python and the zip's address:

   ```powershell
   $py = "$env:LOCALAPPDATA\Programs\AITutor-Test\python\python.exe"
   $zip = "https://github.com/navgurukul/AI_tutor_offline/releases/download/installer-1.0.1-test1/AITutor-app-1.0.1-<commit>-windows.zip"
   & $py -c "import json,pathlib,sys; f=pathlib.Path('C:/feed'); (f/'feed.json').write_text(json.dumps({'manifest_contract':1,'release_json':(f/'release-online.json').read_text('utf-8'),'signature':(f/'release-online.json.sig').read_text('ascii'),'url':sys.argv[1]}),'utf-8')" $zip
   cd C:\feed; & $py -c "import http.server as h; h.SimpleHTTPRequestHandler.extensions_map['.json']='application/json'; h.test(h.SimpleHTTPRequestHandler, port=8799, bind='127.0.0.1')"
   ```

   Leave that window open. In `%LOCALAPPDATA%\Programs\AITutor-Test\config\launcher.json`, set `"update_endpoint": "http://127.0.0.1:8799/feed.json"`.
4. **Update.** Close MITRA and open it. The feed window shows `GET /feed.json`; MITRA downloads the zip from GitHub and checks it, and after a minute or two the profile picker offers **Update now**. Choose it. **Check:** MITRA opens again with the new heading and "Version 1.0.1" under it, the chat is still there, and `current.json` names `app-1.0.1` as `current` and `app-1.0.0` as `previous`. To test without the click, close and reopen MITRA instead. To test going back, use step 6 of the next section with a broken version 1.0.2.
5. **Clean up.** Delete the throwaway branch, its tag and its pre-release. Never merge them.

## Test an update on one laptop, built by hand

To test updates before any of the above is set up, or without GitHub (no GitHub run or release, Supabase or team key), build two or three versions on one Windows laptop, install the first, and let it update itself from a feed the laptop serves itself. The updater accepts plain HTTP only from `127.0.0.1`.

**Needs:** Windows 10 or 11; Python 3.12 from python.org; uv; Node 24 and pnpm 10; git; `gh auth login` (the build downloads the textbook library); Visual Studio 2022 or its Build Tools with **Desktop development with C++** (the build copies the C++ runtime from it); Inno Setup 6.6 or later; about 15 GB free and internet. The first build downloads about 1.5 GB; later builds reuse it.

1. **Get the code and a test key.** In a clone, `git checkout feature/149-update-now` (the whole of #149). Then make a key pair for this test only, never the team's:

   ```powershell
   uv run --project backend --with cryptography python backend/tools/payload/release_key.py new
   $env:AITUTOR_RELEASE_SIGNING_KEY = "<the private key it printed>"
   $env:AITUTOR_RELEASE_PUBLIC_KEY = "<the public key it printed>"
   ```

   Keep this PowerShell window for every build below: the builds read both values from it.
2. **Start from what laptops have.** Install the 1.0.0 online installer (`AITutor-Setup-1.0.0-91d0e8c.exe`), let its first start finish, make a profile and ask a question. Pin MITRA to the taskbar.
3. **Version 1.0.1, the installer.** In `backend/pyproject.toml`, change `version = "1.0.0"` to `version = "1.0.1"` (don't commit it). Then:

   ```powershell
   python backend/tools/payload/build_payload.py --out build/payload
   $cur = (Get-Content build/payload/current.json -Raw | ConvertFrom-Json).current
   $b = Get-Content "build/payload/$($cur.app)/config/build.json" -Raw | ConvertFrom-Json
   & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" "/DPayload=$PWD\build\payload" "/DAppVersion=$($b.app_version)" "/DBuildId=$($b.commit)" "/DPayloadMB=$($b.payload_mb)" "/DUpdateEndpoint=http://127.0.0.1:8799/feed.json" packaging\installer\AITutor.iss
   ```

   Run `build\installer\AITutor-Setup-1.0.1-*.exe` over 1.0.0. **Check:** the chat is still there; the pinned icon still opens MITRA; `%LOCALAPPDATA%\Programs\AITutor-Test\` now has `app-1.0.1\`, a `runtime-<id>\` and `current.json`.
4. **Version 1.0.2, the update.** Set the version to `1.0.2`, then build, sign and serve it:

   ```powershell
   python backend/tools/payload/build_payload.py --out build/payload
   uv run --project backend --frozen --with cryptography python backend/tools/payload/release_key.py sign build/release/release-online.json
   New-Item -ItemType Directory -Force C:\feed | Out-Null; Remove-Item C:\feed\* -ErrorAction SilentlyContinue
   Copy-Item build\release\AITutor-app-*-windows.zip C:\feed\
   python -c "import json,pathlib; r=pathlib.Path('build/release'); z=next(r.glob('AITutor-app-*-windows.zip')); pathlib.Path('C:/feed/feed.json').write_text(json.dumps({'manifest_contract':1,'release_json':(r/'release-online.json').read_text('utf-8'),'signature':(r/'release-online.json.sig').read_text('ascii'),'url':'http://127.0.0.1:8799/'+z.name}),'utf-8')"
   ```

   In a second window, leave the feed running: `cd C:\feed; python -c "import http.server as h; h.SimpleHTTPRequestHandler.extensions_map['.json']='application/json'; h.test(h.SimpleHTTPRequestHandler, port=8799, bind='127.0.0.1')"`.
5. **Update.** Close MITRA if it is open (it last asked when the feed was not there yet), then open it. It asks the feed as soon as it starts (the feed window shows `GET /feed.json`, then the zip). When the download is checked, the profile picker shows the update: choose **Update now**. The window closes and MITRA opens again as 1.0.2. **Check:** the chats are all there; in `current.json`, `current` is 1.0.2 and `previous` 1.0.1; `%LOCALAPPDATA%\AITutor-Test\logs\launcher.log` has `update.staged` and `update.apply_requested`. To test the other way in, repeat steps 4 and 5 with 1.0.3, and close and reopen MITRA once more instead of clicking.
6. **A broken version goes back.** Set the version to `1.0.4` and add `raise SystemExit("broken on purpose")` as the first line of `backend/src/ai_tutor/api/serve.py`. Build, sign and remake the feed as in step 4. Close MITRA, open it, and choose **Update now**: the new version fails to start (close any error it shows), and MITRA opens again as the version before, with the chats as they were. Open MITRA once more: it tries the broken version a second time, then never again (`%LOCALAPPDATA%\AITutor-Test\updates\bad.json` lists it, and the feed window shows no new download). `logs\start.log` tells each step.
7. **Clean up.** `git checkout backend/pyproject.toml backend/src/ai_tutor/api/serve.py`, and close the feed window.

**Send back:** the Windows edition, whether Smart App Control is on (Windows Security → App & browser control), which checks passed, and for anything that failed, `%LOCALAPPDATA%\AITutor-Test\logs\start.log`, `launcher.log` and `updates\status.json`.
