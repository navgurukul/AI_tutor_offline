"""Assembles everything the Windows installer copies onto a laptop, into one folder.

    python3 backend/tools/payload/build_payload.py --out build/payload

Runs on macOS, Linux or Windows; only the installer compile (packaging/installer) needs
Windows, and on other systems the crt step needs --crt-dir. Needs uv and pnpm, and the network:
every download is checked against packaging/pins/ and backend/uv.lock, and the build stops on
any mismatch. Downloads are kept in --cache, so a second run is quick.

The payload holds program files only. The installer copies it, unchanged, to
%LOCALAPPDATA%\\Programs\\AITutor-Test\\, and the models download on the laptop the first time
the AI Tutor starts (launcher\\aitutor_models.py), from the list this build writes:

    python\\          CPython 3.12 for Windows, with every locked wheel in Lib\\site-packages, and
                     the Visual C++ runtime DLLs beside python.exe (no admin rights to install it)
    ollama\\          ollama.exe and its CPU runners
    web\\             the built UI, served by tutor-api
    profiles\\        reference-8gb.toml
    launcher\\        aitutor_launcher.py, aitutor_models.py and the icon
    config\\          build.json (what went in), expected-files.json (for --check), models.json
                     (what the laptop downloads) and models.ini (its sizes, for Setup)
    library\\         user-library.db, the textbook library the installer puts in the data
                     folder rather than the app folder, and library.ini, which names it for Setup

Steps, in order (--only and --skip take these names):
    python crt ollama packages web models library app manifest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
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
STEPS = ("python", "crt", "ollama", "packages", "web", "models", "library", "app", "manifest")
WINDOWS_TARGET = ["--python-platform", "x86_64-pc-windows-msvc", "--python-version", "3.12"]

# Build-time only, never imported by the app: C headers, link libraries, the IDE.
PRUNE_DIRS = ("python/include", "python/libs", "python/Lib/idlelib", "python/Scripts")
# Files the installed app's --check looks for: one per thing that must be there. Ollama is checked
# where launcher.json points, since a lite install uses the POC's copy. The models are not here:
# they download on the first start, and `--check --models` checks them.
EXPECTED_FILES = (
    "python/python.exe",
    "python/pythonw.exe",
    "python/msvcp140.dll",
    "python/Lib/site-packages/sqlite_vec/vec0.dll",
    "profiles/reference-8gb.toml",
    "web/index.html",
    "launcher/aitutor_launcher.py",
    "launcher/aitutor_models.py",
    "launcher/aitutor.ico",
    "config/models.json",
)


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
    pin = pins()["python"]
    archive = fetch(pin["url"], cache / "downloads" / f"cpython-{pin['version']}-windows.tar.gz",
                    pin["size"], pin["sha256"])
    target = payload / "python"
    if target.exists():
        shutil.rmtree(target)
    with tarfile.open(archive) as tar:
        tar.extractall(payload, filter="data")  # the archive's top folder is python/
    if not (target / "python.exe").is_file():
        raise SystemExit("The Python archive has no python/python.exe.")
    log(f"python {pin['version']} extracted")


def step_crt(payload: Path, cache: Path, crt_dir: Path | None = None) -> None:
    """The Visual C++ runtime, app-local: onnxruntime and pymupdf import msvcp140.dll, which a
    fresh Windows does not have, and the installer runs without the admin rights vc_redist
    needs. Windows looks for a .pyd's DLLs in python.exe's folder first, so they go there, as
    the whole matching set from one Visual Studio redistributable folder."""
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
    pin = pins()["ollama"]
    archive = fetch(pin["url"], cache / "downloads" / f"ollama-windows-amd64-v{pin['version']}.zip",
                    pin["size"], pin["sha256"])
    target = fresh(payload / "ollama")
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


def step_packages(payload: Path, cache: Path) -> None:
    """Every wheel uv.lock pins, for Windows, plus the backend itself, into site-packages."""
    site = payload / "python" / "Lib" / "site-packages"
    if not (payload / "python" / "python.exe").is_file():
        raise SystemExit("Run the python step first.")
    work = Path(tempfile.mkdtemp(prefix="payload-packages-"))
    try:
        requirements = work / "requirements.txt"
        run(["uv", "export", "--project", BACKEND, "--frozen", "--no-dev", "--no-emit-project",
             "--extra", "ollama", "--extra", "speech-piper", "--format", "requirements-txt",
             "--output-file", requirements], capture_output=True)
        wheel = build_backend_wheel(work)
        common = ["uv", "pip", "install", "--target", site, *WINDOWS_TARGET, "--no-deps",
                  "--no-build", "--link-mode", "copy"]
        run([*common, "-r", requirements], cwd=BACKEND)
        run([*common, wheel])
    finally:
        shutil.rmtree(work, ignore_errors=True)

    foreign = [p for p in site.rglob("*") if p.suffix in (".so", ".dylib")]
    if foreign:
        raise SystemExit(f"Non-Windows binaries in the payload, such as {foreign[0]}.")
    if not (site / "sqlite_vec" / "vec0.dll").is_file():
        raise SystemExit("sqlite-vec has no vec0.dll: vector search would be dead on device.")
    forbidden = (
        "torch", "torchgen", "functorch", "sentence_transformers", "transformers", "safetensors",
    )
    if any((site / name).exists() for name in forbidden):
        raise SystemExit("The runtime payload unexpectedly contains a PyTorch model dependency.")
    log(f"packages installed: {sum(1 for _ in site.rglob('*.pyd'))} .pyd files")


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
    copy_tree(frontend / "dist", payload / "web")


def step_models(payload: Path, cache: Path) -> None:
    """What the laptop downloads the first time the AI Tutor starts, from the pins:
    config/models.json, which launcher/aitutor_models.py reads, and config/models.ini, the
    sizes Setup's checks need. Smallest first, so the speech models are in place early.

    Nothing large is downloaded here. Each address is asked for its first byte, so a file the
    laptop could not fetch, or one that changed upstream, stops the build, not a first start."""
    groups = [tts_group(), translation_group(), hindi_stt_group(), stt_group(), e5_group(),
              chat_model_group()]
    dests = [file["dest"] for group in groups for file in group["files"]]
    if len(dests) != len(set(dests)):
        raise SystemExit("Two model files would land in the same place.")
    for group in groups:
        for file in group["files"]:
            check_published(file)

    config = payload / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "models.json").write_text(json.dumps({"groups": groups}, indent=1) + "\n",
                                        encoding="utf-8")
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
    """The Piper voice, where AI_TUTOR_TTS_MODEL_DIR points: models\\tts."""
    pin = json.loads((PINS / "tts-model.json").read_text(encoding="utf-8"))
    return {"id": "tts", "label": "the voice", "files": [
        model_file(hugging_face(pin["upstream"], pin["revision"], asset["path"]), f"tts/{name}",
                   asset["size"], asset["sha256"])
        for name, asset in pin["files"].items()]}


def translation_group() -> dict:
    """The two Hindi models, in models\\translation\\<direction>, where the tutor looks for them.
    HPLT publishes only Marian weights, so these come from our own converted copy."""
    pin = json.loads((PINS / "translation-models.json").read_text(encoding="utf-8"))
    if not pin["revision"]:
        raise SystemExit("translation-models.json has no revision: publish the converted models "
                         "first (packaging/installer/README.md).")
    return {"id": "translation", "label": "Hindi translation", "files": [
        model_file(hugging_face(pin["upstream"], pin["revision"], f"{direction}/{name}"),
                   f"translation/{direction}/{name}", asset["size"], asset["sha256"])
        for direction, model in pin["models"].items()
        for name, asset in model["files"].items()]}


def stt_group() -> dict:
    """Canary, the fallback for dictation in English."""
    return speech_group("stt-canary-model.json", "stt", "speech recognition")


def hindi_stt_group() -> dict:
    """IndicConformer, the fallback for dictation in Hindi. It has to be here for a laptop that
    stays offline, which can never fetch Chrome's Hindi pack."""
    return speech_group("stt-indic-conformer-model.json", "stt_hindi", "Hindi speech recognition")


def speech_group(pin_name: str, group_id: str, label: str) -> dict:
    """One model, in models\\stt\\<model>, with the model-manifest.json the speech provider checks
    before it loads, as ai_tutor.tools.fetch_stt_model writes it."""
    pin = json.loads((PINS / pin_name).read_text(encoding="utf-8"))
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
    return {"id": group_id, "label": label, "files": files,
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
    """The profile, the launcher and what the build put in."""
    (payload / "profiles").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BACKEND / "profiles" / "reference-8gb.toml", payload / "profiles")
    installer = REPO / "packaging" / "installer"
    copy_tree(installer / "launcher", payload / "launcher")
    shutil.copy2(installer / "aitutor.ico", payload / "launcher" / "aitutor.ico")

    library = content_pins()["textbook_library"]

    profile = (BACKEND / "profiles" / "reference-8gb.toml").read_text(encoding="utf-8")
    if f'"{pins()["chat_model"]["tag"]}"' not in profile:
        raise SystemExit("reference-8gb.toml and pins/runtime.json name different chat models.")
    script = (installer / "AITutor.iss").read_text(encoding="utf-8")
    # A lite install copies exactly these files from a tester's E5 folder.
    e5_files = "|".join(sorted(name.replace("/", "\\") for name in pins()["embedding_model"]["files"]))
    if f'#define E5Files "{e5_files}"' not in script:
        raise SystemExit("AITutor.iss and pins/runtime.json list different E5 files.")

    config = payload / "config"
    config.mkdir(exist_ok=True)
    crt = config / "vc-crt.json"
    (config / "expected-files.json").write_text(json.dumps(EXPECTED_FILES, indent=2) + "\n",
                                               encoding="utf-8")
    commit = run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True).stdout
    dirty = run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO,
                capture_output=True).stdout.strip()
    (config / "build.json").write_text(json.dumps({
        "app_version": app_version(),
        "commit": commit.strip() + ("-dirty" if dirty else ""),
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "python": pins()["python"]["version"],
        "ollama": pins()["ollama"]["version"],
        "chat_model": pins()["chat_model"]["tag"],
        "embedding_model": f"{pins()['embedding_model']['model_id']}@{pins()['embedding_model']['revision'][:12]}",
        "vc_crt": json.loads(crt.read_text(encoding="utf-8"))["version"] if crt.is_file() else None,
        "textbook_library": (f"{library['release']}: {library['books']} books"
                             if (payload / "library" / "user-library.db").is_file() else None),
    }, indent=2) + "\n", encoding="utf-8")


def app_version() -> str:
    for line in (BACKEND / "pyproject.toml").read_text(encoding="utf-8").splitlines():
        if line.startswith("version = "):
            return line.split('"')[1]
    raise SystemExit("backend/pyproject.toml has no version.")


def step_manifest(payload: Path, cache: Path) -> None:
    """Prunes build-only files, compiles every .py ahead of time, checks the expected files,
    and records a SHA-256 for every file in config/manifest.json."""
    # models\ and redist\ are what builds before first-start downloads left in a reused --out.
    for relative in (*PRUNE_DIRS, "models", "redist"):
        shutil.rmtree(payload / relative, ignore_errors=True)
    site = payload / "python" / "Lib" / "site-packages"
    for library in site.rglob("*.lib"):  # link-time import libraries
        library.unlink()
    for junk in [*payload.rglob("__pycache__"), *payload.rglob(".DS_Store")]:
        shutil.rmtree(junk) if junk.is_dir() else junk.unlink()

    # The launcher tells Python never to write .pyc files in the app folder, so they ship
    # compiled; hash-based .pyc files stay valid however the installer sets file times.
    compiled = subprocess.run(
        [str(build_python()), "-m", "compileall", "-q", "-j", "0",
         "--invalidation-mode", "unchecked-hash", str(payload / "python" / "Lib")],
        text=True, capture_output=True, check=False)  # a few unparsable files are expected
    failures = [line for line in compiled.stdout.splitlines() if "Error" in line]
    log(f"compiled .pyc files ({len(failures)} source files could not be compiled, left as .py)")

    missing = [relative for relative in EXPECTED_FILES if not (payload / relative).is_file()]
    if missing:
        raise SystemExit(f"The payload is missing {', '.join(missing)}.")

    # The installer's free-space check needs the installed size, and what the first start adds.
    build_json = payload / "config" / "build.json"
    build = json.loads(build_json.read_text(encoding="utf-8"))
    installed = sum(p.stat().st_size for p in payload.rglob("*") if p.is_file())
    build["payload_mb"] = round(installed / 1048576)
    listed = json.loads((payload / "config" / "models.json").read_text(encoding="utf-8"))
    build["models_mb"] = round(sum(file["size"] for group in listed["groups"]
                                   for file in group["files"]) / 1048576)
    build_json.write_text(json.dumps(build, indent=2) + "\n", encoding="utf-8")

    entries = {}
    total = 0
    for path in sorted(payload.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            relative = path.relative_to(payload).as_posix()
            entries[relative] = {"size": path.stat().st_size, "sha256": sha256(path)}
            total += path.stat().st_size
    (payload / "config" / "manifest.json").write_text(
        json.dumps({"files": len(entries), "bytes": total, "sha256": entries}, indent=1) + "\n",
        encoding="utf-8")
    log(f"payload: {len(entries)} files, {total / 1e9:.2f} GB")
    for top in sorted(p for p in payload.iterdir() if p.is_dir()):
        size = sum(f.stat().st_size for f in top.rglob("*") if f.is_file())
        log(f"  {top.name + '/':<12} {size / 1e6:9.0f} MB")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=REPO / "build" / "payload")
    parser.add_argument("--cache", type=Path, default=REPO / "build" / "cache")
    parser.add_argument("--crt-dir", type=Path,
                        help="the Visual C++ runtime folder to copy beside python.exe, "
                             ".../VC/Redist/MSVC/<version>/x64/Microsoft.VC143.CRT; found with "
                             "vswhere on Windows, needed elsewhere")
    parser.add_argument("--only", nargs="+", choices=STEPS, help="run just these steps")
    parser.add_argument("--skip", nargs="+", choices=STEPS, default=[], help="skip these steps")
    args = parser.parse_args()

    need("uv")
    payload, cache = args.out.resolve(), args.cache.resolve()
    payload.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    for step in STEPS:
        if step in args.skip or (args.only and step not in args.only):
            continue
        log(f"--- {step}")
        if step == "crt":
            step_crt(payload, cache, args.crt_dir.expanduser().resolve() if args.crt_dir else None)
        else:
            globals()[f"step_{step}"](payload, cache)
    log(f"done in {(time.monotonic() - started) / 60:.1f} min: {payload}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
