# AI Tutor auto-updater manifest

This document records the shared updater trust and policy protocol. The native installation
supervisors and application/UI lifecycle integration are not complete. Package installation
continues to fail closed on Windows and macOS, and automatic startup installation is disabled.

## Configuration

The updater endpoint is not installed by default. RMS or the packaging team must
provide a stable HTTPS URL and it must be supplied through:

```text
AITUTOR_UPDATE_URL=https://host/path/latest.json
```

HTTP endpoints are rejected. An unset endpoint returns `endpoint_missing`
without network activity.

No RMS endpoint is hardcoded in this repository.

## Manifest contract

The endpoint returns `application/json` containing schema version 1:

```json
{
  "schema": 1,
  "version": "1.1.0",
  "published_at": "2026-12-21T11:00:00Z",
  "minimum_supported_version": "1.0.0",
  "notes": ["Improve startup reliability."],
  "packages": {
    "windows-x86_64": {
      "url": "https://cdn.example/AITutor-1.1.0-x64.exe",
      "sha256": "64-character lowercase or uppercase hexadecimal SHA-256",
      "size": 123456789,
      "signature": "optional-package-signature"
    },
    "macos-arm64": {
      "url": "https://cdn.example/AITutor-1.1.0-macos-arm64.pkg",
      "sha256": "64-character lowercase or uppercase hexadecimal SHA-256",
      "size": 123456789,
      "signature": "optional-package-signature"
    },
    "macos-x86_64": {
      "url": "https://cdn.example/AITutor-1.1.0-macos-x86_64.pkg",
      "sha256": "64-character lowercase or uppercase hexadecimal SHA-256",
      "size": 123456789
    }
  }
}
```

### Rules

- `schema` must be integer `1`.
- `version` must be a valid SemVer 2.0.0 version.
- `published_at` must be a timezone-bearing RFC 3339 timestamp.
- `minimum_supported_version`, when present, must be valid SemVer.
- `notes` must be an array of strings.
- `packages` must be a non-empty object.
- Package keys use `windows-x86_64`, `macos-arm64`, or `macos-x86_64`.
- Package URLs must use HTTPS.
- `sha256` must be exactly 64 hexadecimal characters.
- `size` must be a non-negative integer.
- `signature`, when present, must be a non-empty string.
- Unknown package keys and unknown top-level fields are allowed for forward
  compatibility. Unknown package values are still validated as package entries
  when present.

Build metadata does not affect SemVer precedence. Prerelease versions precede
their matching release according to SemVer 2.0.0.

The Python implementation reads the canonical application version from
`backend/pyproject.toml` for source checkouts. An installed payload's
`config/build.json.app_version` is authoritative for update comparisons.
Generated commit metadata remains diagnostic metadata and is not used for
update ordering.

## Check outcomes

The independent checker returns one of these statuses:

| Status | Meaning |
|---|---|
| `update_available` | A newer valid release package exists for this platform |
| `up_to_date` | The installed version is equal or newer |
| `endpoint_missing` | No update endpoint was configured |
| `endpoint_unavailable` | The endpoint is HTTP, returns an HTTP error, or is otherwise unusable |
| `network_error` | DNS, connection, timeout, or transport failed |
| `invalid_manifest` | JSON, encoding, schema, or fields are invalid |
| `unsupported_platform` | Platform/architecture is unknown or no matching package exists |
| `unsupported_version` | The installed version is invalid or below `minimum_supported_version` |

The checker never raises for endpoint/network/manifest failures. Manifest
parsing remains an independent, strict function for unit tests.

## RMS integration requirements

RMS must confirm and provide:

1. A stable HTTPS manifest endpoint.
2. CDN/package download domains.
3. Whether release URLs are immutable or can be replaced.
4. Current Windows, Apple Silicon, and Intel package URLs.
5. Package size and SHA-256 values.
6. The package signing mechanism and signature format.
7. Release publication, depublication, and rollback policies.
8. Required minimum supported versions.
9. Whether lite and online Windows variants use separate package entries.
10. Device enrollment or authorization requirements.
11. Cache, retry, and CDN redirect behaviour.
12. Expected update rollout and release-note format.

No RMS API or package endpoint assumptions are included in Phase 1.

## Release generation

The future release workflow should:

1. Build existing Windows and macOS installer variants.
2. Verify all packages.
3. Record exact package size and SHA-256.
4. Sign the package and/or manifest.
5. Publish only after every required platform package succeeds.
6. Upload or deploy the manifest as the last published release step.
7. Deactivate or replace the manifest atomically rather than publishing a
   partially populated release.

## Phase 2 package download contract

The current Phase 2 compatibility path consumes a selected platform package
from the schema-1 manifest. It streams to temporary storage, supports HTTP
range resume, checks the package SHA-256, and verifies a detached Ed25519
signature over the digest. This path does not authenticate surrounding
manifest metadata. New release integrations should use the signed envelope
contract below; until a pinned production trust store and release workflow are
deployed, this code is not a production update authorization system.

### Integrity and authenticity

The legacy package `sha256` protects against a truncated or corrupted download.
Its `signature` contains a base64 Ed25519 signature over the 32-byte SHA-256
digest, not over package text or manifest JSON. Signature verification uses
the Python `cryptography` package.

The existing compatibility downloader accepts a key through:

- `AITUTOR_UPDATE_PUBLIC_KEY` as PEM text or raw 32-byte key base64.
- `AITUTOR_UPDATE_PUBLIC_KEY_FILE` as a PEM or raw key file.
- A future payload configuration path passed directly to the downloader.

These inputs are for compatibility and development only; they are not
production trust roots. Production public keys must be pinned by the
application/supervisor and must not come from environment variables or
writable configuration.

Legacy package download intentionally refuses:

- packages with no `signature`;
- packages with no configured trusted public key;
- packages whose signature or public key is malformed;
- packages whose cryptographic verifier is unavailable.

This is a safe fail-closed state. It must not be reported as a completed,
signed package release when signing infrastructure is absent.

## Signed release envelope schema version 1

Schema version 1 is retained for explicit compatibility and downloader tests. It does not carry
rollout or device policy and is not accepted by the automatic update checker.

The new trust foundation signs one package's complete release metadata. A wire
envelope is a JSON object with exactly these fields:

```json
{"architecture":"x86_64","channel":"stable","key_id":"release-2026-a","notes":["Improve startup reliability."],"package_sha256":"<64 lowercase hex characters>","package_size":123456789,"package_url":"https://updates.example/AITutor-1.1.0-x64.exe","platform":"windows","schema_version":1,"version":"1.1.0"}
```

`platform` is `windows` or `macos`; supported architectures are `x86_64` and
`arm64` (Windows currently accepts `x86_64`). The size is a positive bounded
integer. URLs must be HTTPS. `notes` is authenticated with the rest of the
metadata. The envelope does not carry its own trust key or signature.

Canonical bytes are compact UTF-8 JSON with object keys sorted lexically, no
insignificant whitespace, fixed ASCII field names, integer-only numeric fields
and valid Unicode scalar strings. This restricted deterministic profile avoids
adding an RFC 8785 dependency. Wire JSON is rejected unless its bytes exactly
match the canonical representation; duplicate keys, unknown fields and
noncanonical encodings are rejected. New fields must preserve these
constraints or adopt a separately versioned canonicalization profile.

The detached signature is standard Base64 of a 64-byte Ed25519 signature over:

```text
AI-TUTOR-RELEASE-ENVELOPE\0v1\0 || canonical-envelope-utf8
```

This domain separation prevents reuse in another protocol. The signature binds
version, channel, platform, architecture, URL, size, digest, key ID and notes.
Download verification checks exact file size and SHA-256 against the verified
envelope. The downloader has a signed-envelope path that verifies metadata
before downloading and preserves immutable package candidates referenced by
unresolved recovery state.

## Trust store, rotation and revocation

`ReleaseTrustStore` is configured separately from downloaded metadata. It
holds multiple key IDs mapped to raw 32-byte Ed25519 public keys and an
explicit revocation set. Unknown and revoked IDs fail verification. A
manifest cannot provide or replace a key. Production keys must be pinned in
the installed application/native supervisor; environment variables and
writable config files are not production roots. No production key is
generated or checked in here.

Trust-store changes use a separate offline root public key pinned in the
application. A canonical sequential trust-store update is signed with the
`AI-TUTOR-TRUST-STORE\0v1\0` domain prefix. Sequence replay/gaps are rejected,
revoked IDs cannot be reactivated, and key removal must be explicitly recorded
as revocation. Rotation can publish old and new release keys together and
revoke the old key in a later root-signed update. Rotating the offline root
requires a trusted application release or another out-of-band trust-root
procedure; the feed cannot replace its own root.

## Automatic release contract version 2

The automatic checker accepts only schema version 2 and an exact
`manifest_contract: "mitra-release-envelope/2"`. The signed object includes `release_id`, version,
platform, architecture, variant (`online`/`lite` on Windows and `standard` on macOS), channel
(`pilot`/`all`), HTTPS `url`, `sha256`, `size_bytes`, `rollout_percent`, `paused`, `required`,
`min_supported_version`, notes and signing key ID. The v2 signature uses the separate
`AI-TUTOR-RELEASE-ENVELOPE\0v2\0` domain prefix. The detached signature authenticates rollout and
release policy along with package bytes metadata. Unknown contracts are rejected and logged.

The shared `aitutor_update_engine.py` persists a random stable installation UUID in the per-user
application data directory. New enrollments use this same UUID as `tutor_devices.install_id`, so
rollout, enrollment, download metadata and pending sidecars share one canonical identity. Existing
`config/online.json` enrollment IDs and their tokens are preserved: update requests send the
canonical UUID as `installation_id` for rollout and the existing enrollment ID as
`device_install_id` for device opt-out lookup. This compatibility field does not rotate or rewrite
an existing enrollment row. Rollout uses the first 64 bits of SHA-256 over
`MITRA-ROLLOUT\0v1\0 || installation_uuid || 0x00 || release_id`, modulo 100. The candidate is
eligible only when its bucket is below `rollout_percent`. Global and known-device switches can
suppress an update; the Supabase defaults are globally off and device on. Missing device enrollment
does not block a check and never changes rollout assignment. A required release still cannot block
offline startup until its package is downloaded and verified. Policy evaluation does not authorize
installation.

`tutor_app_releases` stores the exact signed fields and detached signature. The read-only
`tutor-release` Edge Function selects by platform, architecture, variant and channel and returns the
stored envelope/signature. Release writes are service-role-only under RLS. It returns no update
when global/device updates are disabled or no release matches.

### Release publishing status

The source now separates release preparation from release activation. The `prepare` command in
`packaging/installer/tools/publish_signed_releases.py` checks the Ed25519 private seed against the
approved public-key pin, copies the built packages, calculates their sizes and SHA-256 digests, and
writes signed envelope documents and detached signatures. It performs no network request. The
workflow uploads package assets, prepares and uploads signed metadata, downloads the published
assets again, and verifies the remote metadata and package bytes before the `activate` command
upserts rows into `tutor_app_releases`. Supabase activation is the last release step.

Asset names are treated as immutable on retry: an existing asset is downloaded and compared with
the local bytes; a mismatch fails instead of replacing it. Use a new release tag when bytes for an
existing asset name differ. The Supabase upsert uses the migration's
`(version, platform, architecture, variant, channel)` unique key and PostgREST merge-duplicates
behavior. A failed upsert leaves uploaded assets without newly activated rows. A successful upsert
means all package and signed metadata assets were already uploaded and verified.

The publisher requires the administrator-configured `AITUTOR_UPDATE_SUPABASE_HOST` value to be the
exact approved lowercase Supabase project hostname. The deployed project ref is not inferred from
`supabase/config.toml` or guessed. `SUPABASE_URL` must be the matching HTTPS root URL with no
credentials, port, path, query, or fragment. The service-role POST rejects redirects. The actual
project hostname must be supplied and verified by the Supabase administrator before activation can
run.

The migration and `tutor-release` GET Edge Function are present in source, but their deployment and
the PostgREST service-role upsert have not been verified against the production project. The
service-role key remains a protected GitHub Actions environment secret; it must never be committed
or embedded in a client payload.

The workflow uses `production-release` for release jobs. GitHub environment reviewers and
deployment-ref restrictions are external settings and have not been established by this repository
file. Administrators must verify those protections, the release tag policy, the Supabase project
hostname, the public-key approval, and the configured signing/service-role credentials.

Release-envelope verification is implemented in Python and in the native Windows release-auth
library. Production payload builds can pin the approved public key at build time, and the native
build can compile the same key. Whether an approved production key is configured in GitHub is an
external state and is not established here. The offline root key for trust-store rotation remains
unconfigured.

## Lifecycle status and platform limits

Manual update check and download controls are wired through the local backend API and launcher
commands. Automatic startup scheduling, six-hour checks, a profile-picker banner, coordination with
lesson/model downloads, and installation are not enabled. The Windows native library implements
Ed25519 envelope and package verification, but the production `--supervise-install` command still
returns `recovery_unavailable`; the durable recovery and install transaction lifecycle is absent.
The Job Object test harness does not by itself authorize production installation.

No macOS native update supervisor or automatic installation lifecycle exists. The current macOS PKG
is unsigned and not notarized, as documented in `packaging/macos/README.md`. The signed release
envelope authenticates package bytes for a verifier; it does not satisfy Gatekeeper requirements.
Neither x86_64 nor arm64 macOS automatic installation is enabled.

### Automatic check and compatibility boundary

`check_for_update()` is the automatic authorization checker. It accepts only a
canonical signed release document (`{"envelope": ..., "signature": ...}`),
verifies it against the explicit trust store, and checks channel, platform,
architecture and SemVer before returning `update_available`. An unsigned
schema-1 manifest is invalid on this path. `check_legacy_manifest_for_update()`
exists only for compatibility callers and its result must not be used to
authorize automatic updates. `download_authorized_update()` rechecks the
envelope and binds download URL, size and digest before returning a package.

Manual check/download call sites exist through the local API and launcher CLI. There is no automatic
startup scheduler, and installation remains disabled. The payload build generates a trust module
from the approved public-key workflow variables; the launcher reads that build-pinned module, not
runtime environment or writable user configuration. Without a key in that build, checks return
`trust_not_configured`. The native verifier similarly requires a key supplied to the production
build.

### Release signing workflow and deployment status

The source workflow uses the `production-release` GitHub Actions environment and the `Installers`
workflow to build/sign packages, upload immutable package and metadata assets, verify their
downloaded bytes, and then activate Supabase rows. Required reviewers and eligible deployment refs
must be configured and verified in GitHub settings; this repository cannot establish that external
state. The workflow also requires the approved Supabase host and matching project URL, signing key
ID/public-key variables, Ed25519 private-key secret, Supabase service-role secret, and Windows
Authenticode credentials. No credential values belong in source.

The private-key/public-key match is checked before package signing and again the signed documents
are validated against the pinned public key before activation. Actual production key approval and
environment protection remain pending external administrator confirmation. The migration and Edge
Function still require deployment and validation against the target project. The release-publishing
code is implemented in source but has not been validated against a live Supabase project.

Publishing metadata does not enable update installation. Windows installation remains blocked by
the disabled supervisor transaction/recovery lifecycle. macOS packages remain unsigned and not
notarized, and automatic installation is not enabled on either platform.

### Download behavior

- Packages are written to an updater-provided temporary directory.
- Existing `.part` files are resumed with HTTP `Range` when the server supports
  it.
- Responses that restart the transfer are written from byte zero.
- `Content-Range` disagreement, oversized responses and short responses fail
  safely.
- SHA-256 mismatch removes the invalid partial package.
- Final cache names include content and signature digests, so different package
  identities cannot overwrite each other. Failed final candidates are retained;
  a retry writes a separate candidate. This preserves any path recorded by an
  unresolved recovery attempt.
- Redirects must remain HTTPS.
- Disk usage is checked before a download is started.
- Offline models, databases, settings, logs and browser profiles are never
  read or modified by this module.

## Earlier Phase 3 prototype contract (not current behavior)

Phase 3 accepts only a package that was already downloaded and verified in
Phase 2. It re-verifies the package SHA-256 and Ed25519 signature before any
installer process is started.

### Windows

- Existing application: `%LOCALAPPDATA%\Programs\AITutor-Test`.
- Persistent data: `%LOCALAPPDATA%\AITutor-Test`.
- The existing Inno Setup package is executed silently with:
  `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS`.
- The helper verifies that no tutor-api or Ollama listener remains reachable
  before moving the application directory.
- The existing application directory is renamed to a sibling backup first.
- Inno Setup retains the existing persistent data and model directories under
  its existing `uninsneveruninstall` rules.
- The installed launcher receives `--check` after Inno Setup exits.

### macOS

- Existing application:
  `~/Applications/AI Tutor (test build).app`.
- Persistent data:
  `~/Library/Application Support/AITutor-Test`.
- The existing PKG is executed with:
  `installer -pkg <package> -target CurrentUserHomeDirectory`.
- The distribution already limits installation to `enable_currentUserHome`,
  requires no system domain and confirms the package's architecture.
- The existing `.app` is renamed to a sibling backup before installation.
- The PKG postinstall keeps the existing persistent data, then runs launcher
  `--check`.
- The helper performs its own launcher check after the PKG command succeeds.

### Backup and rollback

1. Refuse installation if AI Tutor is reachable on ports 8756 or 11435.
2. Reverify package size, SHA-256 and signature.
3. Check application-volume and temporary-storage disk space.
4. Snapshot existing persistent roots without copying or deleting models.
5. Rename only the application directory/bundle to a sibling backup.
6. Run the existing platform installer.
7. Run `aitutor_launcher.py --check` against the new application.
8. Compare persistent roots against the pre-install snapshot.
9. Delete the backup only after all checks pass.

Any installer failure, launcher-check failure or persistent-data change restores
the sibling backup and leaves a diagnostic result. The helper never calls the
launcher, starts AI Tutor or launches a browser.

### Not in Phase 3

Phase 3 does not schedule update checks, select manifests, download packages,
restart AI Tutor, or integrate with launcher startup. Those actions require a
separate reviewed orchestration phase.

### Prototype security notes (not process-supervision guarantees)

- Installer helpers use a per-platform sibling lock before backup or package
  execution. macOS also consults the launcher lock and Windows consults the
  existing launcher mutex when available.
- Manifest version, package key and target architecture are optional request
  fields but should be supplied by production orchestration. When supplied,
  stale or wrong-platform releases are rejected before installer execution.
- Windows PE x86-64/x86/arm64 metadata is checked before execution for Windows
  requests that provide a target architecture.
- macOS package architecture remains enforced primarily by the existing
  distribution `hostArchitectures` gate; real Apple Silicon and Intel smoke
  tests remain mandatory.
- Application rollback is atomic: a failed restore first quarantines only the
  partial application path and restores the sibling backup instead of deleting
  application state unconditionally.
- Persistent roots are snapshotted with selected file backups. Existing files
  and symlinks are restored on detected failure, and newly created persistent
  entries are removed when they can be identified safely.
- The prototype deleted a temporary package after an install attempt by
  default. Current Stage 2A refuses before installer execution and retains the
  verified package on that refusal. Final downloader candidates use
  content-and-signature-specific paths and are not deleted after verification
  failure, so a later download cannot replace a path held by an unresolved
  recovery record.

### Mandatory install context and rollback safety

- Every installation request must include:
  - manifest release version
  - exact package key
  - target platform
  - target architecture
- Missing or mismatched context rejects the package before any backup or
  installer process starts.
- The installed `config/build.json.app_version` must match the manifest version
  after installation.
- Windows packages must contain a valid x86-64 PE header. Malformed PE data,
  unknown machine types and unsupported architectures are rejected.
- macOS package architecture remains enforced by the existing PKG distribution
  `hostArchitectures` gate and matching package key/host architecture.
- The earlier Python prototype used a POSIX process group on macOS and a Job
  Object on Windows. These mechanisms were not accepted as production-safe
  process-tree supervision. The prototype does not establish that detached
  macOS descendants are gone or that Windows Job Object ownership survives a
  supervisor crash.
- Protected persistent data includes databases, models, configuration and
  profiles. Browser caches, logs and application caches are excluded from
  persistent-data rollback decisions.
- Large protected files are copied to staging before app modification. A
  complete staging copy, disk or permission failure aborts installation.
- Unknown newly created protected persistent entries are left untouched and
  cause `rollback_blocked`, rather than being guessed or deleted.
- Windows Inno Setup registry and known shortcuts are snapshotted and restored
  after failed/rolled-back installations where Windows APIs permit it. Registry
  migration, third-party side effects and reboot state still require real
  Windows testing.

## Current Stage 2A shared recovery protocol

The shared Python layer is a policy and durable-record layer. It does not own
operating-system process trees and does not treat a Python caller, installer
parent exit, PID, process-group disappearance, or persisted Job Object name as
proof that an installer and its descendants have stopped.

The protocol states are `clear` (no record), `prepared`, `installer_starting`,
`installer_running`, `validating`, `rollback_pending`, `complete`,
`rolled_back`, and `manual_recovery`. Normal state writes require the active
installation lock and preserve installation identity, owner SID where
applicable, attempt UUID, package path and digest, and expected backup path.
`manual_recovery` has no ordinary transition out. The manual decision API only
records the operator's identity, selected action, details and process-stop
attestation. The receipt is an audit of the operator's claim; it does not prove
process termination, clear the recovery record, clear the active-attempt marker
or permit installation resumption, rollback or artifact cleanup.

Stage 2A intentionally refuses to run a package installer because no platform
supervisor is implemented yet. It returns `recovery_unavailable` before moving
the application directory, keeps the verified package, and leaves the existing
application unchanged. Stage 2A does not perform installation, rollback, or
destructive artifact cleanup. Backup, restore, package-removal, and
backup-removal entry points refuse directly, including their leaf helpers;
this remains true when recovery metadata is unresolved, corrupt, or unreadable.
Python-private helpers (names beginning with `_`) are code organization only,
not a security boundary. Stage 2A's safety comes from refusing destructive
operations because no trusted supervisor integration exists.

Existing application directories with missing identity metadata are refused;
the shared layer does not regenerate an ID. Explicit first-install identity
initialization is available only while the destination application directory
does not exist. Legacy installations missing identity metadata require an
explicit migration or reinstall procedure before updates can be enabled.

### Stage 2B Windows native supervisor foundation (current)

`packaging/installer/native/windows/aitutor_supervisor.cpp` contains the native
per-user Job Object process runner. It creates children suspended, configures
`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` without breakaway flags, assigns the
process before resuming it, tracks Job Object active-process accounting, and
on timeout terminates the job and waits for zero active processes. Its
test-only build exercises assignment-before-execution, descendants, active
accounting, breakaway refusal, forced termination and no-trust refusal.

The production executable's `--supervise-install` command currently returns
`recovery_unavailable` before it starts an installer or changes application
files. The release-auth library implements native Ed25519 envelope and package
verification using libsodium. A production build accepts a build-pinned key ID
and public key, but release-key approval and protected GitHub configuration
must be confirmed externally. The Stage 2A identity/journal/lock transition and
supervisor-owned install, health-check, and rollback lifecycle are not
implemented. Python does not invoke an enabled installation transaction;
`install_verified_update()` retains its refusal gate. The helper is included in
the Windows payload as a fail-closed foundation, not an enabled updater.

The Windows workflow uses the hosted MSVC developer environment to build both
production and test-only executables and runs native tests on `windows-latest`.
Test modes and fixture keys are compiled only into the test executable. The
native release-auth library verifies Ed25519 envelopes and package digests with
libsodium; the production key is supplied at build time and is not read from
release metadata or writable user configuration. This verifier is separate
from the still-disabled production installation transaction described above.

The helper and installer are currently unsigned. A valid Ed25519 update
signature authenticates package authorization only after a trusted verifier
checks it; it does not make the helper a Windows-trusted publisher or prevent
local replacement of an unsigned per-user installation. Authenticode signing
remains a separate publisher identity and binary-integrity mechanism.

Remaining Stage 2B work includes native envelope/key verification, owner SID
and installation identity checks, durable journal and OS lock integration,
authenticated Python-to-native requests, and a supervisor-owned backup,
install, validation and rollback sequence. Until those pieces exist, no
installer process or application mutation is permitted.

### macOS native helper foundation

`packaging/macos/native/aitutor_macos_supervisor.swift` is built separately for
arm64 and x86_64 on the corresponding hosted runners. Its test mode uses
`posix_spawn` with a new process group, waits for a parent and known group
members, and tests timeout termination. A process group does not contain a
descendant that calls `setsid` or changes groups. The helper does not infer
ownership across helper crashes or reboot, and these tests do not establish
containment of arbitrary PKG scripts.

The production `--supervise-install` command refuses before inspecting or
running a package because no production release key is pinned. It does not
stop the backend/Ollama, replace the app bundle, launch `installer`, relaunch
MITRA, authorize rollback, or update the recovery journal. The macOS package
workflow compiles and tests the helper for both architectures and includes it
in each PKG, but Python and the package scripts do not use it as an update
supervisor. There is no privileged daemon. macOS update installation remains
disabled until a reviewed package-script contract, trust verification,
durable recovery integration, health validation, and safe manual fallback are
implemented.
