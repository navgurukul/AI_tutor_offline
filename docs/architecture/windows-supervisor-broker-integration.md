# Windows supervisor broker integration points

This document records the native validation milestone. It does not claim an authenticated broker or installer lifecycle is implemented. Release publishing remains **INCOMPLETE**: local signed-release generation is not connected to artifact upload or Supabase release-row publication.

## Validated primitives in Windows CI

The test supervisor executable uses real Win32 process and Job Object APIs. Its harness checks kill-on-close behavior, process membership, prestarted process lifetime relative to a separately created launcher job, ancestor-job membership, and an explicit `PROC_THREAD_ATTRIBUTE_HANDLE_LIST` that excludes an unrelated inheritable handle. The configured workflow job is `windows-native-overlapped-pipe-tests`; it is intended to build and execute the native fixtures and Python broker tests. No passing Windows Actions result has been verified yet.

## Broker integration points

1. In `aitutor_launcher.py`, start the validated `<app>\\launcher\\aitutor_supervisor.exe` before `Stack()` constructs `JobObject`. Do not request breakaway. If `IsProcessInJob` says the broker is contained by an ancestor job, mark broker unavailable and leave normal startup unaffected.
2. Create an anonymous pipe with `CreatePipe`; clear inheritance on the launcher write end. Launch with `STARTUPINFOEX` and `PROC_THREAD_ATTRIBUTE_HANDLE_LIST` containing only the broker read handle. Close the launcher's copy of the read handle immediately after process creation.
3. Generate a CSPRNG one-use secret in launcher memory and deliver it only through the private pipe protocol. Bind the authenticated request to launcher PID plus process creation time, canonical installation root, canonical package/cache location, pending sidecar identity, and expiry. Reject duplicate requests and pipe EOF without authorization.
4. Native startup verifies its own canonical executable path under the installation's launcher directory, checks `IsProcessInJob`, and refuses the broker role if it remains in any job. It must not depend on a path or key supplied by the request as executable identity evidence.
5. Before any later install operation, the broker independently verifies production release trust and pending metadata, owns the existing installation lock and recovery transitions, confirms launcher/job shutdown, and only then may request the existing installation lifecycle. With production trust unset, it must refuse before package execution.

The native test build may exercise IPC framing with disposable values, but production code must not compile test keys or treat the one-use secret as release authorization. Job membership proves containment status only; it does not authenticate release signatures or authorize installation.
