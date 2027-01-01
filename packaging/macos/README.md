# macOS test installer

Builds `AITutor-Setup-<version>-<commit>-macos.pkg` for Apple silicon and
`AITutor-Setup-<version>-<commit>-macos-intel.pkg` for Intel Macs. Like the Windows online
installer, each carries the AI Tutor itself (Python, Ollama, the built UI and the textbook
library) but no models: the first start downloads them (about 2.7 GB), shows how far it got, and
carries on where it stopped if it is interrupted.

| | |
|---|---|
| **Needs** | macOS 14 Sonoma or later, which Ollama needs. `-macos.pkg` needs Apple silicon (M1 or later); `-macos-intel.pkg` needs an Intel Mac, such as a 2019 or 2020 one on macOS 26 Tahoe, the last macOS for Intel. Internet on the first start. |
| **Installs** | For the user who runs it, like the Windows installer, with no administrator's password: `~/Applications/AI Tutor (test build).app`, with the program inside it |
| **Data** | `~/Library/Application Support/AITutor-Test`: the downloaded models, the textbook library, the student's books and history, and the logs |

Like the Windows build, this is a **test build** for internal testing. It is unsigned and not
notarized.

## Build it

**On GitHub (recommended).** The **Installers** workflow (`.github/workflows/installers.yml`)
builds one platform per tag. `Mac` in the tag builds the Apple-silicon installer, `Mac_Intel` the
Intel one (both case-sensitive), and a tag with neither the Windows installers:

```bash
git tag installer-0.1.0-test6-Mac          # Apple silicon
git tag installer-0.1.0-test6-Mac_Intel    # Intel
git push origin installer-0.1.0-test6-Mac installer-0.1.0-test6-Mac_Intel
```

Each Mac installer builds on a runner with its CPU (`macos-15` for Apple silicon,
`macos-15-intel` for Intel), which also runs the payload's `--check`: every expected file, and the
bundled Python loading sqlite-vec, ONNX Runtime and the speech libraries. They are uploaded as the
artifacts `AITutor-Setup-<tag>-macos` and `AITutor-Setup-<tag>-macos-intel`. A release tag works
the same way: `installer-1.1.0` for Windows, `installer-1.1.0-Mac` and `installer-1.1.0-Mac_Intel`
for the Macs.

**By hand, on a Mac**, with uv, pnpm, gh (signed in) and the network. Use `--target macos-intel`
for the Intel installer; an Apple-silicon Mac builds it, but only an Intel Mac can run its
`--check`:

```bash
python3 backend/tools/payload/build_payload.py --target macos --out build/payload-macos
# check it, as the installer will:
AITUTOR_DATA_DIR=/tmp/aitutor-check build/payload-macos/python/bin/python3 \
  build/payload-macos/launcher/aitutor_launcher.py --check
packaging/macos/build_pkg.sh build/payload-macos build/installer/macos
```

Set `AITUTOR_LLM_GATEWAY` before building the payload to have the app register for the online
model, as the workflow does; unset, Ollama answers everything.

## Install it

1. Unzip the artifact and double-click the `.pkg`.
2. macOS says it cannot verify the developer, since the build is unsigned. Click **Done**, then
   open **System Settings → Privacy & Security**, scroll down and click **Open Anyway** next to
   the installer's name. On macOS 14 you can instead Control-click the `.pkg` and choose **Open**.
3. Go through the installer. It installs for you only and asks for no password. At the end it
   checks that the bundled Python and Ollama run; if that fails, the install fails and
   `~/Library/Application Support/AITutor-Test/logs/launcher.log` says why.
4. Open **AI Tutor (test build)** from Launchpad, Spotlight, or the Applications folder in your
   home folder. The first start downloads the models before the tutor opens; closing it keeps
   what arrived for next time.

From a script, with no window: `installer -pkg <file>.pkg -target CurrentUserHomeDirectory`, run
as the user it is for (no `sudo`).

A Mac that has an earlier test build, which installed in `/Applications` for every user, keeps
it until it is deleted (with an administrator's password). Delete it first, so Launchpad shows
one AI Tutor; its data in `/Users/Shared/AITutor-Test` is not used any more.

The app opens the tutor in a Chrome or Edge app window when either is installed, and closing that
window stops the tutor. Without them it opens in the default browser (Safari) and shows a small
**AI Tutor is running** window: closing that window, or quitting the app from the Dock, stops it.
Safari or Chrome asks once for the microphone.

## What the installer does

The installer runs everything as the user installing it, never as root.

- **preinstall** removes an earlier `~/Applications/AI Tutor (test build).app`, so no file from
  an older build lingers. Data in `~/Library/Application Support/AITutor-Test` is never touched.
- The package copies the app to `~/Applications`. Files an installer copies are not quarantined,
  which is why this is a `.pkg` rather than a `.dmg`: from a downloaded disk image, Gatekeeper
  would stop the bundled `python3` and `ollama` one by one.
- **postinstall** creates `~/Library/Application Support/AITutor-Test/{data,logs}`, copies the
  textbook library there unless one is already there (it holds students' own books too), and
  runs the launcher's `--check`.

To start again with the library this build carries, quit the app, delete
`~/Library/Application Support/AITutor-Test/data/user-library.db`, and run the installer again.

## Uninstall

As the user who installed it, with no password:

```bash
rm -rf "$HOME/Applications/AI Tutor (test build).app"
pkgutil --volume "$HOME" --forget org.navgurukul.aitutor.test
# and, to remove the models, the student's data and the logs too:
rm -rf "$HOME/Library/Application Support/AITutor-Test"
```

## Differences from the Windows build

- One variant, the online one. There is no lite `.pkg`.
- Ollama uses the Mac's GPU (Metal) on Apple silicon. On an Intel Mac it runs on the CPU, like
  the Windows build, so answers are slower.
- macOS has no job objects. Quitting stops Ollama and tutor-api; if the app is force quit, the
  next start stops whatever it left running.
- The launcher and the payload layout are the same as on Windows, under
  `AI Tutor (test build).app/Contents/Resources/app/`.
