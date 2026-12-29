# Issue 149: Windows validation and handover

## Current status

The local HTTPS feed tests exercise signed metadata discovery, package size and SHA-256 validation, interrupted download resume, staging, downgrade rejection, and network failure. Their package is synthetic. They do not run an Inno Setup update.

The native supervisor source and all three native targets compile. Native supervisor and pipe runtime execution has not completed on the current Windows host because Windows Application Control blocks the executables. The CI workflow must report this as blocked, with the executable and Windows error, rather than as a pass. No security policy should be changed to run these tests.

There is no completed real-installer version A to version B E2E result yet.

## Windows package and runtime

- Package: per-user Inno Setup installer, one EXE per variant; online and lite variants are built.
- Architecture: x64 only. The installer declares Windows 10 version 1809 (build 17763) as its minimum.
- Installer build requirement: Inno Setup 6.6 or later; the repository pins 6.7.3 for builds.
- The installer runs as the signed-in user and does not require administrator rights.
- The Windows payload includes CPython 3.12.15 and an app-local Visual C++ runtime (minimum pinned version 14.44). The online variant includes CPU-only Ollama 0.40.0. The lite variant expects an existing compatible Ollama installation.
- MITRA uses Edge or Chrome when available and falls back to the default browser. The MITRA browser profile is separate from the user's normal browser profile.

## Update trust and endpoints

- The installed launcher configuration sets update_url to the signed release metadata endpoint. The metadata points to the HTTPS installer package.
- A local test build must set update_url to its isolated test feed. It must not inherit a production endpoint.
- The launcher and native supervisor must pin the same Ed25519 public key and key ID. The public key is 32 raw bytes encoded as Base64; key IDs must match the release trust validator's lowercase identifier rules.
- The signing private key must remain outside the payload. For local E2E, use a newly generated test-only key, keep its seed in the isolated test workspace, and destroy it with that workspace. Never reuse production signing material.
- The current pytest feed creates its own ephemeral key in-process and only proves Python feed behavior. The new loopback-only packaging/installer/tools/serve_local_test_update_feed.py serves a real installer EXE and a signed envelope using MITRA_LOCAL_TEST_ED25519_SEED_B64. It does not change trust configuration; the test payload and test supervisor must already pin the matching public key.
- Use HTTPS whose certificate is accepted by the Windows Python runtime and whose hostname matches the feed URL. Do not turn off certificate validation.
- The update client needs network access to the metadata endpoint and package URL. First-start model downloads also need the hosts listed in packaging/installer/README.md. The online answer gateway is optional and separate from update distribution.

## Real-installer E2E plan

Run this only on an approved x64 Windows validation machine with a test identity and disposable directories. Record the commit, package hashes, key ID, feed URL, supervisor binary hash, Windows version, and test log paths.

1. Create two isolated source/build snapshots without switching the shared checkout. Snapshot A must have a lower semantic version than B. Build separate online payload directories using backend/tools/payload/build_payload.py with target windows, variant online, channel all, and separate --out paths. Use the same pinned dependencies for both.
2. Generate a temporary Ed25519 test key. Set AITUTOR_UPDATE_SIGNING_KEY_ID and AITUTOR_UPDATE_SIGNING_PUBLIC_KEY_B64 to the test key's ID and public key for each build. Configure the A and B payload launcher trust with packaging/installer/tools/configure_release_trust.py. Build the native supervisor for each payload with the same test key ID and public key in the build environment. Confirm no private-key file is included in either payload.
3. In both disposable source snapshots, use the same unique test InstallName and AppId, distinct from the normal MITRA values. The installer derives its default data_dir from InstallName, so this isolates both the app path and %LOCALAPPDATA% data root while letting B upgrade A. Compile both installers with the pinned Inno Setup compiler. Set distinct AppVersion and BuildId values and set UpdateEndpoint to the isolated HTTPS feed. Do not target the operator's normal MITRA directories.
4. Install A silently into the isolated app root with the existing Inno Setup parameters, including /VERYSILENT, /SUPPRESSMSGBOXES, /NORESTART, /CLOSEAPPLICATIONS, /DIR, and /LOG. Start A with its bundled Python launcher and verify launcher --check reports A.
5. Before updating, create and close a real test profile and chat through the application. Checkpoint the SQLite database. Write distinct sentinel settings and token files, a small sentinel model tree, a log file, and a browser-profile file under the isolated data root.
6. Put the actual B installer in the local HTTPS feed. Start packaging/installer/tools/serve_local_test_update_feed.py with --package pointing at B, --version B, --key-id matching the pinned test key, and the test TLS certificate and private key. Set MITRA_LOCAL_TEST_ED25519_SEED_B64 only in the disposable test process environment. The helper binds only to a loopback IP, signs the envelope with B's exact byte size and SHA-256, and serves the installer with range support. Use a fixed, preselected free port so UpdateEndpoint in the installers matches the server URL. Confirm the feed serves the exact bytes and the launcher uses the test endpoint and trust pin.
7. Start A. Run the existing signed update check and download path; verify status reports B staged. Check the staged package digest and size independently. Then run the existing pending-update handoff through the bundled native supervisor. Do not call a fake install hook for this E2E.
8. Wait for the supervisor transaction to finish. Verify the app build metadata and launcher --check report B, then launch MITRA and verify the live /health response reports status ok and version B.
9. Compare the pre-update and post-update sentinel tree hashes. Verify the test profile and chat through the application, not only by checking file existence. Verify settings, token, logs, models, and browser-profile files match. Ignore expected update status, cache, and transaction files when comparing.
10. For rollback, use a separate isolated A install and a B build snapshot whose test-only /health route returns HTTP 503 or a non-ok health body. Keep the normal launcher, installer, broker, and supervisor paths. Start the normal supervisor update flow and verify B passes the installed-build check, starts as the real application process, fails the supervisor's real /health check, and causes the supervisor to restore A, relaunch A, and report A healthy. Recheck all data sentinel hashes and the profile/chat through the application. Do not replace the installer or restart operations with mocked hooks.
11. Repeat with a deliberately failing installer exit and with an application restart failure if the approved environment provides safe fault-injection controls. Keep each failure case in a fresh disposable installation so a failed case cannot contaminate the success case.

The current local feed test does not include steps 3 through 10. The local signed-package feed runner is prepared, but it has not been exercised with a real installer, and actual Inno Setup plus native supervisor installation remain required before calling this E2E complete.

## Data preservation checklist

For the standard online installer, launcher data_dir is %LOCALAPPDATA%\AITutor-Test. In the E2E test snapshots, use the unique test InstallName in place of AITutor-Test. Capture hashes and a file listing before and after the update for:

- Profiles, sessions, and chats: data\tutor.db. Create records through MITRA and checkpoint SQLite before hashing.
- Student library: data\user-library.db, when present.
- Models: models\, including a small isolated test sentinel. Do not copy production model files into the test.
- Settings and update preference: config\update-preferences.json. The installed app's generated launcher.json is under the application root; separately record it to confirm the configured test endpoint survives as expected.
- Online enrollment token and identity: config\online.json and config\update-installation-id, using only disposable test values.
- Logs: logs\.
- MITRA browser profile: Browser\.

The Inno Setup script replaces application directories such as python, ollama, web, profiles, and launcher. Persistent student data is configured under the separate per-user data root. Existing Python transaction tests cover selected persistence behavior, but that does not replace the real installer checks above.

## Build, install, and verify commands

On an approved Windows machine, enter the Visual Studio x64 developer environment, then build native production and test targets using packaging/installer/native/windows/build.ps1. For the local integration suite, run uv run --project backend --frozen python -m pytest packaging/installer/tests/test_aitutor_local_update_feed.py -q. For the full installer Python suite, run uv run --project backend --frozen python -m pytest packaging/installer/tests -q.

Run native supervisor tests with the test executable and --run-native-tests packaging/installer/tests/fixtures. Run the pipe test executable separately. Run the real broker Python tests only after native runtime is permitted, setting AITUTOR_TEST_SUPERVISOR_EXE to the resolved path of the test supervisor executable.

For an installed test build, invoke the bundled launcher with --check, then --check-update, --download-update, and --install-pending as appropriate. The installation step must use the normal native supervisor handoff. Preserve the Inno Setup /LOG output and the updater and supervisor logs from the isolated data root.

## RMS handover boundary

Before a production RMS handover, the release owner must provide an approved public signing key and key ID, authenticated out of band, and establish the protected private signing key and Windows code-signing identity in their approved release system. Production trust is currently fail-closed until those owner decisions are complete.

The MITRA team owns signed package construction, release metadata and package integrity, native supervisor behavior, the test evidence, supported Windows requirements, and recovery instructions. The RMS team owns deployment and distribution through RMS, device targeting and rings, installation scheduling and user communication, RMS-side logging and support escalation, and coordination of rollback or redeployment. No RMS integration or RMS deployment is implemented here.

## Handover gate

Do not report RMS-ready until an approved Windows environment has run the native supervisor, pipe, and broker runtime tests and recorded a successful real installer A to B update, B health check, data-preservation comparison, and A rollback after a real health-check failure. Also record any policy allowlisting required for the signed release binaries. Do not weaken Windows Application Control or other endpoint security to satisfy this gate.
