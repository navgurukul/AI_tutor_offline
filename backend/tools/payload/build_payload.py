"""Assembles everything an installer copies onto a laptop, into one folder.

    python3 backend/tools/payload/build_payload.py --out build/payload
    python3 backend/tools/payload/build_payload.py --target macos --out build/payload-macos
    python3 backend/tools/payload/build_payload.py --target macos-intel --out build/payload-macos

The Windows payload builds on macOS, Linux or Windows; only the installer compile
(packaging/installer) needs Windows, and on other systems the crt step needs --crt-dir. A Mac
payload (Apple silicon, or an Intel Mac, macOS 14 or later) builds on any Mac, and
packaging/macos/build_pkg.sh turns it into a .pkg. Needs uv and pnpm, and the network: every
download is checked against packaging/pins/ and backend/uv.lock, and the build stops on any
mismatch. Downloads are kept in --cache, so a second run is quick.

The payload holds program files only. The installer copies it, unchanged, to
%LOCALAPPDATA%\\Programs\\AITutor-Test\\, and the models download on the laptop the first time
the AI Tutor starts (launcher\\aitutor_models.py), from the list this build writes:

    python\\          CPython 3.12 for Windows, and the Visual C++ runtime DLLs beside python.exe
                     (no admin rights to install it)
    start\\           aitutor_start.py, which the shortcuts run, and the icon
    launcher\\        aitutor_launcher.py, which only hands over to the starter: what pins made
                     before #149 run
    current.json     which version folder the starter opens, with its runtime (#149)
    runtime-<id>\\    site-packages\\ (every locked wheel) and ollama\\ (ollama.exe and its CPU
                     runners). The id is a hash of both, so versions that need the same share one
    app-<version>\\   one version of MITRA, which an update replaces whole:
      site-packages\\ the backend itself (ai_tutor)
      web\\           the built UI, served by tutor-api (on the first start, by the launcher)
      profiles\\      reference-8gb.toml
      launcher\\      aitutor_launcher.py, aitutor_models.py, aitutor_setup.py, aitutor_update.py
                     (the updater) and the icon
      config\\        app.json (its version and runtime id), build.json (what went in),
                     expected-files.json (for --check), models.json (what the laptop downloads),
                     manifest.json (every file's SHA-256) and release_key.json (the public key
                     updates are checked with, from AITUTOR_RELEASE_PUBLIC_KEY; none without it)
    config\\          models.ini (the download's sizes, for Setup), layout.ini (the two folder
                     names, for Setup) and vc-crt.json
    library\\         user-library.db, the textbook library the installer puts in the data
                     folder rather than the app folder, and library.ini, which names it for Setup

A Mac payload is flat, as Windows' was before #149: python/ (python/bin/python3, with the wheels
in python/lib/python3.12/site-packages), ollama/, and the app folder's web/, profiles/, launcher/
and config/ beside them. It has the macOS Ollama, no Visual C++ runtime (the crt step does
nothing), and a config/launcher.json, which on Windows Setup writes: the install's name, which
names the data folder (~/Library/Application Support/AITutor-Test, per user, as %LOCALAPPDATA% is
on Windows), and the online model's gateway (AITUTOR_LLM_GATEWAY, when set). Its models
download on the first start too.

Steps, in order (--only and --skip take these names):
    python crt ollama packages web models library app manifest release

The release step (Windows only) writes what an update needs into --release-dir (build/release),
outside the payload, so no installer carries it (#149, packaging/installer/README.md):
    AITutor-app-<version>-<commit>-windows.zip   the app-<version> folder exactly as installed,
                     with manifest.json at its root: {"files": {path: sha256}} for every other file
    release-online.json, release-lite.json        what CI signs (release_key.py sign) and the
                     Supabase row carries: version, platform, variant, runtime_id, the zip's
                     sha256 and size_bytes, and min_supported_version (AITUTOR_MIN_SUPPORTED_VERSION,
                     else 1.0.0). One line, no newline at the end: the signature covers these bytes
"""

from __future__ import annotations

import argparse
import base64
import binascii
import fnmatch
import functools
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
PINS = REPO / "packaging" / "pins"
STEPS = ("python", "crt", "ollama", "packages", "web", "models", "library", "app", "manifest",
         "release")
VARIANTS = ("online", "lite")
# What the release step writes, and so all a --release-dir may hold when it is emptied.
RELEASE_FILES = re.compile(r"AITutor-app-.+\.zip|release-(online|lite)\.json(\.sig)?")
TARGETS = ("windows", "macos", "macos-intel")
WINDOWS_TARGET = ["--python-platform", "x86_64-pc-windows-msvc", "--python-version", "3.12"]
# uv's names for each Mac's CPU; Ollama needs macOS 14.
MACOS_PLATFORMS = {"macos": "aarch64-apple-darwin", "macos-intel": "x86_64-apple-darwin"}
MACOS_MIN = "14.0"
# Mach-O CPU types, for checking every binary a Mac payload carries.
CPU_TYPES = {"macos": 0x0100000C, "macos-intel": 0x01000007}  # arm64, x86_64

# Build-time only, never imported by the app: C headers, link libraries, the IDE.
PRUNE_DIRS = ("python/include", "python/libs", "python/Lib/idlelib", "python/Scripts")
MACOS_PRUNE_DIRS = ("python/include", "python/share", "python/lib/python3.12/idlelib",
                    "python/lib/python3.12/config-3.12-darwin")
# Files the installed app's --check looks for: one per thing that must be there. On Windows,
# Ollama is checked where launcher.json points, since a lite install uses the POC's copy. The
# models are not here: they download on the first start, and `--check --models` checks them.
# Relative to the install; on Windows the app files are in app-<version>/ (Target.expected_files).
COMMON_EXPECTED_FILES = (
    "profiles/reference-8gb.toml",
    "web/index.html",
    "launcher/aitutor_launcher.py",
    "launcher/aitutor_models.py",
    "launcher/aitutor_setup.py",
    "launcher/aitutor.ico",
    "config/models.json",
)
EXPECTED_FILES = (
    "python/python.exe",
    "python/pythonw.exe",
    "python/msvcp140.dll",
    "start/aitutor_start.py",
    "start/aitutor.ico",
    "launcher/aitutor_launcher.py",  # for pins made before #149
    "current.json",
    "{runtime}/site-packages/sqlite_vec/vec0.dll",
    "{app}/launcher/aitutor_update.py",
    *("{app}/" + relative for relative in COMMON_EXPECTED_FILES),
)
MACOS_EXPECTED_FILES = (
    "python/bin/python3",
    "python/lib/python3.12/site-packages/sqlite_vec/vec0.dylib",
    "ollama/ollama",
    *COMMON_EXPECTED_FILES,
)


class Target:
    """What differs between the Windows and the Mac payloads. Set once, in main()."""

    name = "windows"

    @classmethod
    def macos(cls) -> bool:
        return cls.name in MACOS_PLATFORMS

    @classmethod
    def runtime(cls, key: str) -> dict:
        """Python and Ollama are pinned per target; the models are shared."""
        if cls.macos() and key in ("python", "ollama"):
            return pins()[cls.name.replace("-", "_")][key]
        return pins()[key]

    @classmethod
    def uv_platform(cls) -> list[str]:
        if cls.macos():
            return ["--python-platform", MACOS_PLATFORMS[cls.name], "--python-version", "3.12"]
        return WINDOWS_TARGET

    @classmethod
    def python(cls, payload: Path) -> Path:
        return payload / "python" / ("bin/python3" if cls.macos() else "python.exe")

    @classmethod
    def app_dir(cls, payload: Path) -> Path:
        """The version's folder: web, launcher, profiles, config, and the backend's package."""
        return payload if cls.macos() else payload / f"app-{app_version()}"

    @classmethod
    def runtime_dir(cls, payload: Path) -> Path:
        """Where the locked wheels and Ollama go."""
        return payload if cls.macos() else payload / f"runtime-{runtime_id()}"

    @classmethod
    def site_packages(cls, payload: Path) -> Path:
        """The locked wheels."""
        if cls.macos():
            return payload / "python" / "lib" / "python3.12" / "site-packages"
        return cls.runtime_dir(payload) / "site-packages"

    @classmethod
    def app_site_packages(cls, payload: Path) -> Path:
        """The backend itself: in the version's folder, so an update brings its own."""
        return cls.site_packages(payload) if cls.macos() else cls.app_dir(payload) / "site-packages"

    @classmethod
    def expected_files(cls) -> tuple[str, ...]:
        if cls.macos():
            return MACOS_EXPECTED_FILES
        names = {"app": cls.app_dir(Path()).name, "runtime": cls.runtime_dir(Path()).name}
        return tuple(relative.format(**names) for relative in EXPECTED_FILES)


def log(message: str) -> None:
    print(f"[payload] {message}", flush=True)


def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
    log("$ " + " ".join(str(arg) for arg in args))
    return subprocess.run([str(arg) for arg in args], check=True, text=True, **kwargs)  # type: ignore[call-overload]


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise SystemExit(f"{tool} is not on PATH; the build machine needs it.")
    return path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url: str, dest: Path, size: int, digest: str) -> Path:
    """Downloads once into the cache; a cached file is re-verified, never trusted."""
    if dest.is_file() and dest.stat().st_size == size and sha256(dest) == digest:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"downloading {url} ({size / 1e6:.0f} MB)")
    partial = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "ai-tutor-payload/1"})
    with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out, 4 * 1024 * 1024)
    actual = sha256(partial)
    if partial.stat().st_size != size or actual != digest:
        partial.unlink()
        raise SystemExit(f"{url}: size or SHA-256 does not match the pin (got {actual}).")
    partial.replace(dest)
    return dest


def pins() -> dict:
    return json.loads((PINS / "runtime.json").read_text(encoding="utf-8"))


def content_pins() -> dict:
    return json.loads((PINS / "content.json").read_text(encoding="utf-8"))


@functools.cache
def requirements() -> str:
    """Every locked wheel the laptop needs, for `uv pip install`, without the backend itself."""
    return run(["uv", "export", "--project", BACKEND, "--frozen", "--no-dev", "--no-emit-project",
                "--extra", "ollama", "--extra", "speech-piper", "--format", "requirements-txt",
                "--no-header"], capture_output=True).stdout


@functools.cache
def runtime_id() -> str:
    """Names the runtime folder after what is in it: the wheels (with their hashes), the Python
    they are built for, Ollama and the target. A version that changes neither names the runtime laptops already have."""
    wheels = [line.strip() for line in requirements().splitlines()
              if line.strip() and not line.lstrip().startswith("#")]
    python = ".".join(Target.runtime("python")["version"].split(".")[:2])  # the wheels' ABI
    what = {"target": Target.name, "python": python, "wheels": wheels,
            "ollama": Target.runtime("ollama")}
    return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()[:12]


def fresh(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def copy_tree(source: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest, ignore=shutil.ignore_patterns(".*.part", "*.part", ".DS_Store"))


def build_python() -> Path:
    """The interpreter the build compiles .pyc files with: same minor version as the payload's,
    so the files are valid there. The backend's uv environment provides it."""
    done = run(["uv", "run", "--project", BACKEND, "--frozen", "--no-dev", "python", "-c",
                "import sys; print(sys.executable); print(sys.version_info[:2] == (3, 12))"],
               capture_output=True)
    executable, ok = done.stdout.strip().splitlines()[-2:]
    if ok != "True":
        raise SystemExit("The backend's Python is not 3.12; .pyc files would not match.")
    return Path(executable)


# ---------------------------------------------------------------------------------- steps


def step_python(payload: Path, cache: Path) -> None:
    pin = Target.runtime("python")
    archive = fetch(pin["url"], cache / "downloads" / f"cpython-{pin['version']}-{Target.name}.tar.gz",
                    pin["size"], pin["sha256"])
    target = payload / "python"
    if target.exists():
        shutil.rmtree(target)
    with tarfile.open(archive) as tar:
        tar.extractall(payload, filter="data")  # the archive's top folder is python/
    if not Target.python(payload).is_file():
        raise SystemExit(f"The Python archive has no {Target.python(payload).relative_to(payload)}.")
    if Target.macos():
        check_cpu(target)
    log(f"python {pin['version']} extracted")


def step_crt(payload: Path, cache: Path, crt_dir: Path | None = None) -> None:
    """The Visual C++ runtime, app-local: onnxruntime and pymupdf import msvcp140.dll, which a
    fresh Windows does not have, and the installer runs without the admin rights vc_redist
    needs. Windows looks for a .pyd's DLLs in python.exe's folder first, so they go there, as
    the whole matching set from one Visual Studio redistributable folder."""
    if Target.macos():
        log("not needed on a Mac")
        return
    if not (payload / "python" / "python.exe").is_file():
        raise SystemExit("Run the python step first.")
    folder = crt_dir or find_crt()
    version = crt_version(folder)
    minimum = pins()["vc_crt"]["min_version"]
    if version_key(version) < version_key(minimum):
        raise SystemExit(f"The Visual C++ runtime in {folder} is {version}; the pin needs "
                         f"{minimum} or later.")
    dlls = sorted(folder.glob("*.dll"))
    if "msvcp140.dll" not in {dll.name.lower() for dll in dlls}:
        raise SystemExit(f"{folder} has no msvcp140.dll; it is not a CRT redistributable folder.")
    for dll in dlls:  # replaces python-build-standalone's own, older vcruntime140*.dll
        shutil.copy2(dll, payload / "python" / dll.name)
    (payload / "config").mkdir(exist_ok=True)
    (payload / "config" / "vc-crt.json").write_text(json.dumps({
        "version": version, "files": {dll.name: sha256(dll) for dll in dlls}}, indent=2) + "\n",
        encoding="utf-8")
    log(f"Visual C++ runtime {version}: {len(dlls)} DLLs beside python.exe")


def find_crt() -> Path:
    """The newest x64 CRT folder of the Visual Studio on this machine, as on the CI runner."""
    if os.name != "nt":
        raise SystemExit("The crt step finds Visual Studio's runtime on Windows only. Elsewhere, "
                         "pass --crt-dir <...>/VC/Redist/MSVC/<version>/x64/Microsoft.VC143.CRT.")
    vswhere = (Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
               / "Microsoft Visual Studio" / "Installer" / "vswhere.exe")
    listing = run([vswhere, "-products", "*", "-property", "installationPath"],
                  capture_output=True).stdout
    # One install folder per line. A folder has spaces (C:\Program Files\...): never split on them.
    installs = [line.strip() for line in listing.splitlines() if line.strip()]
    folders = [folder for install in installs
               for folder in Path(install).glob("VC/Redist/MSVC/*/x64/Microsoft.VC14*.CRT")
               if crt_version(folder, strict=False)]
    if not folders:
        raise SystemExit("No Visual C++ redistributable folder found; install Visual Studio's "
                         "C++ build tools, or pass --crt-dir.")
    return max(folders, key=lambda folder: version_key(crt_version(folder)))


def crt_version(folder: Path, strict: bool = True) -> str:
    """The version is the MSVC folder's name: .../VC/Redist/MSVC/14.44.35112/x64/Microsoft...CRT."""
    name = folder.resolve().parents[1].name
    if all(part.isdigit() for part in name.split(".")) and name.count(".") >= 1:
        return name
    if strict:
        raise SystemExit(f"{folder} is not inside VC/Redist/MSVC/<version>/x64/, so its version "
                         "is unknown. Point --crt-dir at Visual Studio's own folder.")
    return ""


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def step_ollama(payload: Path, cache: Path) -> None:
    if Target.macos():
        return step_ollama_macos(payload, cache)
    pin = pins()["ollama"]
    archive = fetch(pin["url"], cache / "downloads" / f"ollama-windows-amd64-v{pin['version']}.zip",
                    pin["size"], pin["sha256"])
    target = fresh(Target.runtime_dir(payload) / "ollama")
    kept = 0
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            name = member.filename.replace("\\", "/")
            if member.is_dir() or any(name.startswith(prefix) for prefix in pin["drop"]):
                continue
            bundle.extract(member, target)
            kept += member.file_size
    for required in ("ollama.exe", "lib/ollama/llama-server.exe", "lib/ollama/ggml-base.dll"):
        if not (target / required).is_file():
            raise SystemExit(f"ollama {pin['version']}: {required} is missing; check 'drop' pins.")
    log(f"ollama {pin['version']}: kept {kept / 1e6:.0f} MB (CPU only)")


def step_ollama_macos(payload: Path, cache: Path) -> None:
    """The macOS Ollama is one universal download; each Mac's payload leaves out the files only
    the other CPU uses (the pins' 'drop')."""
    pin = Target.runtime("ollama")
    archive = fetch(pin["url"], cache / "downloads" / f"ollama-darwin-v{pin['version']}.tgz",
                    pin["size"], pin["sha256"])
    target = fresh(Target.runtime_dir(payload) / "ollama")
    with tarfile.open(archive) as tar:
        members = [member for member in tar.getmembers()
                   if not any(fnmatch.fnmatch(member.name.removeprefix("./"), pattern)
                              for pattern in pin["drop"])]
        tar.extractall(target, members=members, filter="data")
    kept = sum(member.size for member in members if member.isfile())
    for required in ("ollama", "llama-server"):
        if not (target / required).is_file():
            raise SystemExit(f"ollama {pin['version']}: {required} is missing; check 'drop' pins.")
    check_cpu(target)
    log(f"ollama {pin['version']} for {Target.name}: kept {kept / 1e6:.0f} MB")


def step_packages(payload: Path, cache: Path) -> None:
    """Every wheel uv.lock pins, for the target, plus the backend itself, into site-packages."""
    site = Target.site_packages(payload)
    if not Target.python(payload).is_file():
        raise SystemExit("Run the python step first.")
    if not Target.macos():  # outside python\, so the python step does not empty them
        fresh(site)
        fresh(Target.app_site_packages(payload))
    work = Path(tempfile.mkdtemp(prefix="payload-packages-"))
    try:
        listed = work / "requirements.txt"
        listed.write_text(requirements(), encoding="utf-8")
        wheel = build_backend_wheel(work)
        common = [*Target.uv_platform(), "--no-deps", "--no-build", "--link-mode", "copy"]
        # uv picks the Mac wheels built for this macOS or older.
        env = {**os.environ, "MACOSX_DEPLOYMENT_TARGET": MACOS_MIN} if Target.macos() else None
        run(["uv", "pip", "install", "--target", site, *common, "-r", listed], cwd=BACKEND, env=env)
        run(["uv", "pip", "install", "--target", Target.app_site_packages(payload), *common, wheel],
            env=env)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    forbidden = (
        "torch", "torchgen", "functorch", "sentence_transformers", "transformers", "safetensors",
    )
    if any((site / name).exists() for name in forbidden):
        raise SystemExit("The runtime payload unexpectedly contains a PyTorch model dependency.")
    if Target.macos():
        check_cpu(site)
        if not (site / "sqlite_vec" / "vec0.dylib").is_file():
            raise SystemExit("sqlite-vec has no vec0.dylib: vector search would be dead on device.")
        log(f"packages installed: {sum(1 for _ in site.rglob('*.so'))} .so files")
        return
    foreign = [p for p in site.rglob("*") if p.suffix in (".so", ".dylib")]
    if foreign:
        raise SystemExit(f"Non-Windows binaries in the payload, such as {foreign[0]}.")
    if not (site / "sqlite_vec" / "vec0.dll").is_file():
        raise SystemExit("sqlite-vec has no vec0.dll: vector search would be dead on device.")
    log(f"packages installed: {sum(1 for _ in site.rglob('*.pyd'))} .pyd files")


MACH_O_THIN = b"\xcf\xfa\xed\xfe"  # 64-bit Mach-O, little-endian
MACH_O_UNIVERSAL = b"\xca\xfe\xba\xbe"  # big-endian slice table (also a Java class's magic)


def check_cpu(folder: Path) -> None:
    """Fails the build when any Mach-O file under folder (Python and its extension modules,
    Ollama and its runners, by their content, not their names) has no code for the target CPU."""
    foreign = [path for path in sorted(folder.rglob("*"))
               if path.is_file() and not path.is_symlink() and mach_o(path)
               and not runs_on_this_cpu(path)]
    if foreign:
        raise SystemExit(f"{len(foreign)} binaries cannot run on {Target.name}, such as {foreign[0]}.")


def mach_o(path: Path) -> bool:
    with path.open("rb") as binary:
        header = binary.read(8)
    if header[:4] == MACH_O_UNIVERSAL:  # a Java class has a version > 30 where a slice count is
        return 0 < int.from_bytes(header[4:8], "big") < 30
    return header[:4] == MACH_O_THIN


def runs_on_this_cpu(path: Path) -> bool:
    """True for a Mach-O file with code for the target Mac's CPU: thin, or one slice of a
    universal file."""
    cpu = CPU_TYPES[Target.name]
    with path.open("rb") as binary:
        header = binary.read(8)
        if header[:4] == MACH_O_THIN:
            return int.from_bytes(header[4:8], "little") == cpu
        if header[:4] == MACH_O_UNIVERSAL:
            count = int.from_bytes(header[4:8], "big")
            slices = binary.read(20 * count)
            return any(int.from_bytes(slices[20 * i:20 * i + 4], "big") == cpu
                       for i in range(count))
    return False


def build_backend_wheel(work: Path) -> Path:
    """Builds ai-tutor-backend from the files Git knows about, so local model folders and
    caches beside the source never end up in the wheel."""
    source = work / "backend"
    listed = run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--",
                  "backend"], cwd=REPO, capture_output=True).stdout.split("\0")
    for relative in filter(None, listed):
        origin = REPO / relative
        if origin.is_file():
            target = work / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origin, target)
    run(["uv", "build", "--wheel", "--out-dir", work / "dist", source], capture_output=True)
    (wheel,) = (work / "dist").glob("ai_tutor_backend-*.whl")
    return wheel


def step_web(payload: Path, cache: Path) -> None:
    frontend = REPO / "frontend"
    pnpm = need("pnpm")
    run([pnpm, "install", "--frozen-lockfile"], cwd=frontend)
    run([pnpm, "build"], cwd=frontend)
    if not (frontend / "dist" / "index.html").is_file():
        raise SystemExit("pnpm build produced no dist/index.html.")
    copy_tree(frontend / "dist", Target.app_dir(payload) / "web")


def step_models(payload: Path, cache: Path) -> None:
    """What the laptop downloads the first time the AI Tutor starts, from the pins:
    config/models.json, which launcher/aitutor_models.py reads, and config/models.ini, the
    sizes Setup's checks need. Smallest first, so the speech models are in place early.

    Nothing large is downloaded here. Each address is asked for its first byte, so a file the
    laptop could not fetch, or one that changed upstream, stops the build, not a first start."""
    groups = [tts_group(), stt_group(), e5_group(), chat_model_group()]
    dests = [file["dest"] for group in groups for file in group["files"]]
    if len(dests) != len(set(dests)):
        raise SystemExit("Two model files would land in the same place.")
    for group in groups:
        for file in group["files"]:
            check_published(file)

    config = payload / "config"
    config.mkdir(parents=True, exist_ok=True)
    (Target.app_dir(payload) / "config").mkdir(parents=True, exist_ok=True)
    (Target.app_dir(payload) / "config" / "models.json").write_text(
        json.dumps({"groups": groups}, indent=1) + "\n", encoding="utf-8")
    sizes = {group["id"]: sum(file["size"] for file in group["files"]) for group in groups}
    e5_size = pins()["embedding_model"]["files"]["model.onnx"]["size"]
    (config / "models.ini").write_text(
        "[download]\n"
        f"all_mb={round(sum(sizes.values()) / 1048576)}\n"
        # lite reuses an earlier AI Tutor's chat model, so it never downloads one
        f"lite_mb={round((sum(sizes.values()) - sizes['chat_model']) / 1048576)}\n"
        "[e5]\n"
        f"model_onnx_size={e5_size}\n", encoding="utf-8")
    for group in groups:
        log(f"{group['label']}: {len(group['files'])} files, {sizes[group['id']] / 1e6:.0f} MB")
    log(f"models.json: {sum(sizes.values()) / 1e9:.2f} GB to download on the first start")


def hugging_face(upstream: str, revision: str, path: str) -> str:
    return f"{upstream.rstrip('/')}/resolve/{revision}/{path}"


def model_file(url: str, dest: str, size: int, digest: str) -> dict:
    return {"url": url, "dest": dest, "size": int(size), "sha256": digest}


def written(dest: str, data: bytes) -> dict:
    return {"dest": dest, "text": data.decode("utf-8"), "sha256": hashlib.sha256(data).hexdigest()}


def tts_group() -> dict:
    """The pinned SPICOR Piper voice, where AI_TUTOR_TTS_MODEL_DIR points."""
    pin = json.loads((PINS / "tts-model.json").read_text(encoding="utf-8"))
    return {"id": "tts", "label": "the voice", "files": [
        model_file(hugging_face(pin["upstream"], pin["revision"], asset["path"]), f"tts-spicor/{name}",
                   asset["size"], asset["sha256"])
        for name, asset in pin["files"].items()]}


def stt_group() -> dict:
    """Canary, in models\\stt\\<model>, with the model-manifest.json the speech provider checks
    at start, as ai_tutor.tools.fetch_stt_model writes it."""
    pin = json.loads((PINS / "stt-canary-model.json").read_text(encoding="utf-8"))
    folder = f"stt/{pin['model_id']}"
    files = [model_file(asset.get("upstream") or hugging_face(pin["upstream"], pin["revision"], name),
                        f"{folder}/{name}", asset["size"], asset["sha256"])
             for name, asset in pin["files"].items()]
    manifest = {
        "model_id": pin["model_id"],
        "candidate": pin["candidate"],
        "upstream": pin["upstream"],
        "revision": pin["revision"],
        "sha256": {name: value["sha256"] for name, value in pin["files"].items()},
    }
    text = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    return {"id": "stt", "label": "speech recognition", "files": files,
            "writes": [written(f"{folder}/model-manifest.json", text)]}


def e5_group() -> dict:
    """E5, only the files it needs, where AITUTOR_EMBEDDING_MODEL_PATH points."""
    pin = pins()["embedding_model"]
    return {"id": "embeddings", "label": "textbook search", "files": [
        model_file(hugging_face(pin["upstream"], pin["revision"], asset.get("source_path", name)),
                   f"embeddings/e5-small/{name}", asset["size"], asset["sha256"])
        for name, asset in pin["files"].items()]}


def chat_model_group() -> dict:
    """The chat model as an Ollama store: every blob from the registry, by digest, and the
    manifest, which is fetched here, checked against its pin and shipped, so the laptop never
    asks the registry what a tag means today. The laptop writes it once every blob is in place.
    The store is writable there, so Ollama 0.40 adds its manifests-v2 folder itself."""
    pin = pins()["chat_model"]
    name, tag = pin["tag"].split(":")
    registry = f"https://registry.ollama.ai/v2/library/{name}"
    raw = fetch_manifest(f"{registry}/manifests/{tag}", pin["manifest"])
    manifest = json.loads(raw)
    layers = [manifest["config"], *manifest["layers"]]
    if set(pin["layers"].values()) != {item["digest"] for item in layers}:
        raise SystemExit(f"{pin['tag']}: the registry manifest lists other layers than the pins.")
    files = [model_file(f"{registry}/blobs/{item['digest']}",
                        f"ollama/blobs/{item['digest'].replace(':', '-')}", item["size"],
                        item["digest"].split(":", 1)[1])
             for item in layers]
    return {"id": "chat_model", "label": "the tutor model", "files": files,
            "writes": [written(f"ollama/manifests/registry.ollama.ai/library/{name}/{tag}", raw)]}


def check_published(file: dict) -> None:
    """Asks for the file's first byte, as the laptop's resumed downloads ask for the rest: the
    host must answer, honour ranges, and hold a file of the pinned size."""
    request = urllib.request.Request(file["url"], headers={
        "Range": "bytes=0-0", "User-Agent": "ai-tutor-payload/1"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            status, content_range = response.status, response.headers.get("Content-Range", "")
    except OSError as error:
        raise SystemExit(f"{file['url']}: {error}; the laptop could not download it.") from error
    if status != 206:
        raise SystemExit(f"{file['url']}: answered {status} to a range request; an interrupted "
                         "download could not resume.")
    if not content_range.endswith(f"/{file['size']}"):
        raise SystemExit(f"{file['url']}: holds a file of another size ({content_range}), not "
                         "the pinned one.")


def fetch_manifest(url: str, digest: str) -> bytes:
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.docker.distribution.manifest.v2+json",
        "User-Agent": "ai-tutor-payload/1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
    if "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
        raise SystemExit(f"{url}: the manifest changed upstream; it no longer matches the pin.")
    return raw


def step_library(payload: Path, cache: Path) -> None:
    """The textbook library. It is too big for git, so it is a release file of this repository,
    which gh downloads (with GH_TOKEN in CI) and the pin checks."""
    pin = content_pins()["textbook_library"]
    archive = cache / "downloads" / pin["asset"]
    if not (archive.is_file() and archive.stat().st_size == pin["size"]
            and sha256(archive) == pin["sha256"]):
        archive.unlink(missing_ok=True)
        archive.parent.mkdir(parents=True, exist_ok=True)
        run([need("gh"), "release", "download", pin["release"], "--repo", pin["repo"],
             "--pattern", pin["asset"], "--dir", archive.parent])
        if archive.stat().st_size != pin["size"] or sha256(archive) != pin["sha256"]:
            archive.unlink()
            raise SystemExit(f"{pin['asset']}: size or SHA-256 does not match the pin.")
    library = fresh(payload / "library")
    with zipfile.ZipFile(archive) as zipped:
        zipped.extract("user-library.db", library)
    db = library / "user-library.db"
    if db.stat().st_size != pin["db_size"] or sha256(db) != pin["db_sha256"]:
        raise SystemExit(f"user-library.db in {pin['asset']} does not match the pin.")
    # Read-only, and the file uses a rollback journal, so this leaves it byte for byte the same.
    conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    try:
        embedded_with = dict(conn.execute("SELECT key, value FROM meta")).get("embedding_model")
    finally:
        conn.close()
    if embedded_with != pins()["embedding_model"]["model_id"]:
        raise SystemExit(f"The library was embedded with {embedded_with}, not the E5 the build "
                         "ships; the tutor would refuse it.")
    (library / "library.ini").write_text(
        f"[library]\nrelease={pin['release']}\nbooks={pin['books']}\ngrades={pin['grades']}\n",
        encoding="utf-8")


def step_app(payload: Path, cache: Path) -> None:
    """The profile, the launcher and what the build put in; on Windows, the starter too."""
    app = Target.app_dir(payload)
    (app / "profiles").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BACKEND / "profiles" / "reference-8gb.toml", app / "profiles")
    installer = REPO / "packaging" / "installer"
    copy_tree(installer / "launcher", app / "launcher")
    shutil.copy2(installer / "aitutor.ico", app / "launcher" / "aitutor.ico")

    library = content_pins()["textbook_library"]

    profile = (BACKEND / "profiles" / "reference-8gb.toml").read_text(encoding="utf-8")
    if f'"{pins()["chat_model"]["tag"]}"' not in profile:
        raise SystemExit("reference-8gb.toml and pins/runtime.json name different chat models.")

    config = app / "config"
    config.mkdir(parents=True, exist_ok=True)
    if Target.macos():
        # Windows Setup writes this at install time; a Mac's .pkg has no such step. The name
        # gives the data folder, ~/Library/Application Support/AITutor-Test, for whoever
        # installed it. The gateway is public (see the Windows workflow).
        settings: dict[str, object] = {
            "name": "AITutor-Test", "llm_gateway": os.environ.get("AITUTOR_LLM_GATEWAY", ""),
        }
        # The prod prompt a release was built with (#79), set by the Installers workflow on a
        # release tag only; a test build has none and gets the live version.
        min_version = os.environ.get("AITUTOR_PROMPT_MIN_VERSION", "")
        if min_version:
            if not min_version.isdigit() or int(min_version) < 1:
                raise SystemExit(
                    f"AITUTOR_PROMPT_MIN_VERSION: expected a version number, not {min_version!r}"
                )
            settings["prompt_min_version"] = int(min_version)
        (config / "launcher.json").write_text(json.dumps(settings, indent=2) + "\n",
                                              encoding="utf-8")
    else:
        script = (installer / "AITutor.iss").read_text(encoding="utf-8")
        # A lite install copies exactly these files from a tester's E5 folder.
        e5_files = "|".join(sorted(name.replace("/", "\\")
                                   for name in pins()["embedding_model"]["files"]))
        if f'#define E5Files "{e5_files}"' not in script:
            raise SystemExit("AITutor.iss and pins/runtime.json list different E5 files.")
        write_release_key(config, os.environ.get("AITUTOR_RELEASE_PUBLIC_KEY", ""))
    crt = payload / "config" / "vc-crt.json"
    (config / "expected-files.json").write_text(
        json.dumps(Target.expected_files(), indent=2) + "\n", encoding="utf-8")
    commit = run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True).stdout
    dirty = run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO,
                capture_output=True).stdout.strip()
    (config / "build.json").write_text(json.dumps({
        "app_version": app_version(),
        "commit": commit.strip() + ("-dirty" if dirty else ""),
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": Target.name,
        "python": Target.runtime("python")["version"],
        "ollama": Target.runtime("ollama")["version"],
        "chat_model": pins()["chat_model"]["tag"],
        "embedding_model": f"{pins()['embedding_model']['model_id']}@{pins()['embedding_model']['revision'][:12]}",
        "vc_crt": json.loads(crt.read_text(encoding="utf-8"))["version"] if crt.is_file() else None,
        "textbook_library": (f"{library['release']}: {library['books']} books"
                             if (payload / "library" / "user-library.db").is_file() else None),
    }, indent=2) + "\n", encoding="utf-8")
    if not Target.macos():
        write_layout(payload)


def write_release_key(config: Path, public_key: str) -> None:
    """config/release_key.json, the Ed25519 public key the updater checks every release with
    (#149). Without one the updater refuses every release, and says so in launcher.log."""
    path = config / "release_key.json"
    path.unlink(missing_ok=True)
    public_key = public_key.strip()
    if not public_key:
        log("warning: AITUTOR_RELEASE_PUBLIC_KEY is not set; this build will refuse every update")
        return
    try:
        raw = base64.b64decode(public_key, validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != 32:
        raise SystemExit("AITUTOR_RELEASE_PUBLIC_KEY: expected the base64 of a 32-byte Ed25519 "
                         "public key (release_key.py new makes one).")
    path.write_text(json.dumps({"ed25519_public_key": public_key}, indent=2) + "\n",
                    encoding="utf-8")


def write_layout(payload: Path) -> None:
    """The starter, the folder names it and Setup need, and the version's runtime (#149)."""
    app, runtime = Target.app_dir(payload).name, Target.runtime_dir(payload).name
    start = payload / "start"
    start.mkdir(exist_ok=True)
    shutil.copy2(REPO / "packaging" / "installer" / "start" / "aitutor_start.py", start)
    shutil.copy2(REPO / "packaging" / "installer" / "aitutor.ico", start)
    shutil.copy2(REPO / "packaging" / "installer" / "start" / "pinned_launcher.py",
                 fresh(payload / "launcher") / "aitutor_launcher.py")
    (payload / "current.json").write_text(
        json.dumps({"current": {"app": app, "runtime": runtime}}, indent=2) + "\n",
        encoding="utf-8")
    (payload / app / "config" / "app.json").write_text(
        json.dumps({"version": app_version(), "runtime_id": runtime_id()}, indent=2) + "\n",
        encoding="utf-8")
    (payload / "config").mkdir(exist_ok=True)
    (payload / "config" / "layout.ini").write_text(
        f"[layout]\napp={app}\nruntime={runtime}\n", encoding="utf-8")


def app_version() -> str:
    for line in (BACKEND / "pyproject.toml").read_text(encoding="utf-8").splitlines():
        if line.startswith("version = "):
            return line.split('"')[1]
    raise SystemExit("backend/pyproject.toml has no version.")


def step_manifest(payload: Path, cache: Path) -> None:
    """Prunes build-only files, compiles every .py ahead of time, checks the expected files,
    and records a SHA-256 for every file in config/manifest.json."""
    # models\ and redist\ are what builds before first-start downloads left in a reused --out.
    for relative in (*(MACOS_PRUNE_DIRS if Target.macos() else PRUNE_DIRS), "models", "redist"):
        shutil.rmtree(payload / relative, ignore_errors=True)
    if not Target.macos():  # what a reused --out keeps from an older version or layout
        app, runtime = Target.app_dir(payload), Target.runtime_dir(payload)
        for old in payload.iterdir():
            if old.is_dir() and old not in (app, runtime) and (
                    old.name.startswith(("app-", "runtime-"))
                    or old.name in ("web", "profiles", "ollama")):
                shutil.rmtree(old)
        for name in ("build.json", "models.json", "expected-files.json", "manifest.json"):
            (payload / "config" / name).unlink(missing_ok=True)
    site = Target.site_packages(payload)
    for library in site.rglob("*.a" if Target.macos() else "*.lib"):  # link-time libraries
        library.unlink()
    for junk in [*payload.rglob("__pycache__"), *payload.rglob(".DS_Store")]:
        shutil.rmtree(junk) if junk.is_dir() else junk.unlink()

    # The launcher tells Python never to write .pyc files in the app folder, so they ship
    # compiled; hash-based .pyc files stay valid however the installer sets file times.
    # The standard library, the wheels and the backend, which a Mac keeps in one folder.
    folders = [site.parent] if Target.macos() else [
        payload / "python" / "Lib", site, Target.app_site_packages(payload)]
    compiled = subprocess.run(
        [str(build_python()), "-m", "compileall", "-q", "-j", "0",
         "--invalidation-mode", "unchecked-hash", *map(str, folders)],
        text=True, capture_output=True, check=False)  # a few unparsable files are expected
    failures = [line for line in compiled.stdout.splitlines() if "Error" in line]
    log(f"compiled .pyc files ({len(failures)} source files could not be compiled, left as .py)")

    missing = [relative for relative in Target.expected_files() if not (payload / relative).is_file()]
    if missing:
        raise SystemExit(f"The payload is missing {', '.join(missing)}.")

    # The installer's free-space check needs the installed size, and what the first start adds.
    # A Mac's Python has symlinks (bin/python3 to python3.12), which take no room.
    config = Target.app_dir(payload) / "config"
    build_json = config / "build.json"
    build = json.loads(build_json.read_text(encoding="utf-8"))
    installed = sum(p.stat().st_size for p in payload.rglob("*")
                    if p.is_file() and not p.is_symlink())
    build["payload_mb"] = round(installed / 1048576)
    listed = json.loads((config / "models.json").read_text(encoding="utf-8"))
    build["models_mb"] = round(sum(file["size"] for group in listed["groups"]
                                   for file in group["files"]) / 1048576)
    build_json.write_text(json.dumps(build, indent=2) + "\n", encoding="utf-8")

    entries = {}
    total = 0
    for path in sorted(payload.rglob("*")):
        if path.is_file() and not path.is_symlink() and path.name != "manifest.json":
            relative = path.relative_to(payload).as_posix()
            entries[relative] = {"size": path.stat().st_size, "sha256": sha256(path)}
            total += path.stat().st_size
    (config / "manifest.json").write_text(
        json.dumps({"files": len(entries), "bytes": total, "sha256": entries}, indent=1) + "\n",
        encoding="utf-8")
    log(f"payload: {len(entries)} files, {total / 1e9:.2f} GB")
    for top in sorted(p for p in payload.iterdir() if p.is_dir()):
        size = sum(f.stat().st_size for f in top.rglob("*") if f.is_file() and not f.is_symlink())
        log(f"  {top.name + '/':<12} {size / 1e6:9.0f} MB")


def step_release(payload: Path, cache: Path, out: Path) -> None:
    """The app package an update downloads, and its release.json per variant (#149)."""
    if Target.macos():
        log("Mac payloads have no version folders yet: no app package")
        return
    if out.is_relative_to(payload):
        raise SystemExit(f"--release-dir {out} is inside the payload; the installers would carry it.")
    if payload.is_relative_to(out):
        raise SystemExit(f"--release-dir {out} holds the payload, which emptying it would delete.")
    # Emptied before each build: only ever a folder of earlier app packages.
    others = [p.name for p in out.iterdir() if not RELEASE_FILES.fullmatch(p.name)] \
        if out.is_dir() else []
    if others:
        raise SystemExit(f"--release-dir {out} holds other files ({', '.join(sorted(others)[:3])}); "
                         "name an empty folder or build/release.")
    app = Target.app_dir(payload)
    commit = json.loads((app / "config" / "build.json").read_text(encoding="utf-8"))["commit"]
    files = {path.relative_to(app).as_posix(): path for path in sorted(app.rglob("*"))
             if path.is_file()}
    if "manifest.json" in files:
        raise SystemExit(f"{app.name} has its own manifest.json, where the package's goes.")
    if any(path.is_symlink() for path in files.values()):
        raise SystemExit(f"{app.name} has a symbolic link; the updater refuses packages with one.")
    out = fresh(out)
    package = out / f"AITutor-app-{app_version()}-{commit}-windows.zip"
    manifest = {"files": {relative: sha256(path) for relative, path in files.items()}}
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=1) + "\n")
        for relative, path in files.items():
            archive.write(path, relative)
    minimum = os.environ.get("AITUTOR_MIN_SUPPORTED_VERSION", "").strip() or "1.0.0"
    if not all(part.isdigit() for part in minimum.split(".")) or minimum.count(".") != 2:
        raise SystemExit(f"AITUTOR_MIN_SUPPORTED_VERSION: expected 1.2.3, not {minimum!r}")
    digest, size = sha256(package), package.stat().st_size
    for variant in VARIANTS:
        release = {"version": app_version(), "platform": "windows", "variant": variant,
                   "runtime_id": runtime_id(), "sha256": digest, "size_bytes": size,
                   "min_supported_version": minimum}
        # No newline at the end: a person pastes this exact text into Supabase.
        (out / f"release-{variant}.json").write_text(
            json.dumps(release, separators=(",", ":")), encoding="utf-8")
    log(f"app package: {package.name}, {len(files)} files, {size / 1e6:.0f} MB, in {out}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--target", choices=TARGETS, default="windows",
                        help="the laptops the payload is for (default: windows)")
    parser.add_argument("--out", type=Path, default=REPO / "build" / "payload")
    parser.add_argument("--cache", type=Path, default=REPO / "build" / "cache")
    parser.add_argument("--crt-dir", type=Path,
                        help="the Visual C++ runtime folder to copy beside python.exe, "
                             ".../VC/Redist/MSVC/<version>/x64/Microsoft.VC143.CRT; found with "
                             "vswhere on Windows, needed elsewhere")
    parser.add_argument("--only", nargs="+", choices=STEPS, help="run just these steps")
    parser.add_argument("--skip", nargs="+", choices=STEPS, default=[], help="skip these steps")
    parser.add_argument("--release-dir", type=Path, default=REPO / "build" / "release",
                        help="where the release step writes the app package (outside --out)")
    args = parser.parse_args()

    need("uv")
    Target.name = args.target
    payload, cache = args.out.resolve(), args.cache.resolve()
    payload.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    for step in STEPS:
        if step in args.skip or (args.only and step not in args.only):
            continue
        log(f"--- {step}")
        if step == "crt":
            step_crt(payload, cache, args.crt_dir.expanduser().resolve() if args.crt_dir else None)
        elif step == "release":
            step_release(payload, cache, args.release_dir.resolve())
        else:
            globals()[f"step_{step}"](payload, cache)
    log(f"done in {(time.monotonic() - started) / 60:.1f} min: {payload}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
