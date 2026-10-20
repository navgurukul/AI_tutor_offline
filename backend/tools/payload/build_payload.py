"""Assembles everything the Windows installer copies onto a laptop, into one folder.

    python3 backend/tools/payload/build_payload.py --out build/payload

Runs on macOS, Linux or Windows; only the installer compile (packaging/installer) needs
Windows. Needs uv and pnpm, and the network: every download is checked against
packaging/pins/ and backend/uv.lock, and the build stops on any mismatch. Downloads are kept
in --cache, so a second run is quick.

The payload, which the installer copies to C:\\Program Files\\AITutor\\ unchanged:

    python\\          CPython 3.12 for Windows, with every locked wheel in Lib\\site-packages
    ollama\\          ollama.exe and its CPU runners
    models\\          ollama\\ (chat model), embeddings\\e5-small, stt\\, tts\\
    web\\             the built UI, served by tutor-api
    profiles\\        reference-8gb.toml
    launcher\\        aitutor_launcher.py and the icon
    config\\          build.json (what went in) and expected-files.json (for --check)
    redist\\          vc_redist.x64.exe, run by the installer and not copied to the app folder
    library\\         user-library.db, the textbook library the installer puts in ProgramData
                     rather than the app folder, and library.ini, which names it for Setup

Steps, in order (--only and --skip take these names):
    python ollama packages web models library app manifest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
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
STEPS = ("python", "ollama", "packages", "web", "models", "library", "app", "manifest")
WINDOWS_TARGET = ["--python-platform", "x86_64-pc-windows-msvc", "--python-version", "3.12"]

# Build-time only, never imported by the app: C headers, link libraries, the IDE.
PRUNE_DIRS = ("python/include", "python/libs", "python/Lib/idlelib", "python/Scripts")
# Files the installed app's --check looks for: one per thing that must be there. Ollama and the
# chat model are checked where launcher.json points, since a lite install uses the POC's copies.
EXPECTED_FILES = (
    "python/python.exe",
    "python/pythonw.exe",
    "python/Lib/site-packages/sqlite_vec/vec0.dll",
    "models/embeddings/e5-small/model.onnx",
    "models/stt/indian-english-zipformer-int8/model-manifest.json",
    "models/stt/case-restorer/model.onnx",
    "models/tts/model.onnx",
    "models/tts/model.json",
    "profiles/reference-8gb.toml",
    "web/index.html",
    "launcher/aitutor_launcher.py",
    "launcher/aitutor.ico",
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


def copy_tree(source: Path, dest: Path, *, exclude_safetensors: bool = False) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    patterns = [".*.part", "*.part", ".DS_Store"]
    if exclude_safetensors:
        patterns.append("*.safetensors")
    shutil.copytree(source, dest, ignore=shutil.ignore_patterns(*patterns))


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


def step_models(payload: Path, cache: Path, ollama_store: Path | None) -> None:
    models = payload / "models"
    models.mkdir(parents=True, exist_ok=True)
    store = cache / "models"

    # Speech: the repository's own provisioning commands, which check every pinned hash and
    # write the model-manifest.json files the providers verify at start.
    env = {**os.environ, "AITUTOR_MODELS_DIR": str(store), "AI_TUTOR_TTS_MODEL_DIR": str(store / "tts")}
    for tool in ("fetch_stt_model", "fetch_stt_case_model", "fetch_tts_model"):
        run(["uv", "run", "--project", BACKEND, "--frozen", "--no-dev", "python", "-m",
             f"ai_tutor.tools.{tool}"], env=env)
    case_model_dir = store / "stt" / "case-restorer"
    run([
        "uv", "run", "--project", BACKEND, "--frozen", "--no-dev", "--group", "model-export",
        "python", REPO / "backend" / "tools" / "export_case_restorer_onnx.py",
        "--model-dir", case_model_dir,
    ])
    case_pin = json.loads((PINS / "stt-case-restorer.json").read_text(encoding="utf-8"))
    for name, asset in case_pin["runtime_files"].items():
        target = case_model_dir / name
        if not target.is_file() or target.stat().st_size != asset["size"] or sha256(target) != asset["sha256"]:
            raise SystemExit(f"Exported case-restoration model {name} does not match its pin.")

    copy_tree(store / "stt", models / "stt", exclude_safetensors=True)
    copy_tree(store / "tts", models / "tts")

    # Embeddings: intfloat/multilingual-e5-small at a pinned revision, only the files E5 needs.
    e5 = pins()["embedding_model"]
    e5_dir = store / "embeddings" / "e5-small"
    for name, asset in e5["files"].items():
        source_name = asset.get("source_path", name)
        fetch(f"{e5['upstream']}/resolve/{e5['revision']}/{source_name}", e5_dir / name,
              asset["size"], asset["sha256"])
    (e5_dir / ".download_complete").write_text(json.dumps(
        {"repo": e5["model_id"], "revision": e5["revision"], "files": len(e5["files"])},
        indent=2) + "\n", encoding="utf-8")
    copy_tree(e5_dir, models / "embeddings" / "e5-small", exclude_safetensors=True)

    stage_chat_model(payload, cache, ollama_store)


def stage_chat_model(payload: Path, cache: Path, seed_store: Path | None) -> None:
    """Builds the Ollama model store the laptop reads, holding only the pinned chat model.

    The manifest and every blob come from Ollama's registry and are checked against the pinned
    digests (blobs already in `seed_store`, such as ~/.ollama/models, are reused once they
    verify). The pinned Ollama then opens the store once, while it is still writable: Ollama
    0.40 adds a manifests-v2 folder and metadata files the first time it reads a store, and
    on a laptop the store sits read-only in Program Files, where those writes would fail.
    """
    pin = pins()["chat_model"]
    name, tag = pin["tag"].split(":")
    registry = f"https://registry.ollama.ai/v2/library/{name}"
    raw = fetch_manifest(f"{registry}/manifests/{tag}", pin["manifest"])
    manifest = json.loads(raw)
    digests = [manifest["config"], *manifest["layers"]]
    if set(pin["layers"].values()) != {item["digest"] for item in digests}:
        raise SystemExit(f"{pin['tag']}: the registry manifest lists other layers than the pins.")

    staging = fresh(cache / "ollama-staging")
    (staging / "blobs").mkdir()
    for item in digests:
        blob_name = item["digest"].replace(":", "-")
        hexdigest = item["digest"].split(":", 1)[1]
        seeded = seed_store / "blobs" / blob_name if seed_store else None
        if seeded and seeded.is_file() and seeded.stat().st_size == item["size"] \
                and sha256(seeded) == hexdigest:
            source = seeded
        else:
            source = fetch(f"{registry}/blobs/{item['digest']}",
                           cache / "ollama-blobs" / blob_name, item["size"], hexdigest)
        shutil.copy2(source, staging / "blobs" / blob_name)
    manifest_path = staging / "manifests" / "registry.ollama.ai" / "library" / name / tag
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_bytes(raw)

    settle_store_with_ollama(payload, staging, pin["tag"])
    copy_tree(staging, payload / "models" / "ollama")
    size = sum(p.stat().st_size for p in (staging / "blobs").iterdir())
    log(f"{pin['tag']}: {size / 1e9:.2f} GB, store settled by ollama {pins()['ollama']['version']}")


def fetch_manifest(url: str, digest: str) -> bytes:
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.docker.distribution.manifest.v2+json",
        "User-Agent": "ai-tutor-payload/1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
    if "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
        raise SystemExit(f"{url}: the manifest changed upstream; it no longer matches the pin.")
    return raw


def settle_store_with_ollama(payload: Path, store: Path, tag: str) -> None:
    """Lets the pinned Ollama finish laying out `store` the way it reads it: the bundled
    ollama.exe on Windows, or the ollama on PATH elsewhere, which must be the same version."""
    pinned = pins()["ollama"]["version"]
    executable = payload / "ollama" / "ollama.exe" if os.name == "nt" else Path(need("ollama"))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}", "OLLAMA_MODELS": str(store),
           "OLLAMA_NOPRUNE": "1"}
    server = subprocess.Popen([str(executable), "serve"], env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"{base}/api/version", timeout=2) as response:
                    version = json.load(response)["version"]
                    break
            except OSError:
                time.sleep(0.3)
        else:
            raise SystemExit("ollama serve did not start to settle the model store.")
        if version != pinned:
            raise SystemExit(f"Settling the store needs ollama {pinned}; {executable} is {version}.")
        with urllib.request.urlopen(f"{base}/api/tags", timeout=60) as response:
            listed = [model["name"] for model in json.load(response)["models"]]
        if tag not in listed:
            raise SystemExit(f"ollama {version} does not list {tag} in the staged store: {listed}")
        request = urllib.request.Request(f"{base}/api/show", data=json.dumps({"model": tag}).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120):
            pass
    finally:
        server.terminate()
        server.wait(timeout=30)
    if not (store / "manifests-v2").is_dir():
        raise SystemExit("ollama did not create manifests-v2; the store would fail read-only.")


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
    """The profile, the launcher, the redistributable and what the build put in."""
    (payload / "profiles").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BACKEND / "profiles" / "reference-8gb.toml", payload / "profiles")
    installer = REPO / "packaging" / "installer"
    copy_tree(installer / "launcher", payload / "launcher")
    shutil.copy2(installer / "aitutor.ico", payload / "launcher" / "aitutor.ico")

    redist = pins()["vc_redist"]
    library = content_pins()["textbook_library"]
    cached = fetch(redist["url"], cache / "downloads" / f"vc_redist-{redist['version']}.x64.exe",
                   redist["size"], redist["sha256"])
    (payload / "redist").mkdir(exist_ok=True)
    shutil.copy2(cached, payload / "redist" / "vc_redist.x64.exe")

    profile = (BACKEND / "profiles" / "reference-8gb.toml").read_text(encoding="utf-8")
    if f'"{pins()["chat_model"]["tag"]}"' not in profile:
        raise SystemExit("reference-8gb.toml and pins/runtime.json name different chat models.")
    script = (installer / "AITutor.iss").read_text(encoding="utf-8")
    if f'#define VCRedistVersion "{redist["version"]}"' not in script:
        raise SystemExit("AITutor.iss and pins/runtime.json name different VC++ runtimes.")
    # A lite install copies exactly these files from a tester's E5 folder.
    e5_files = "|".join(sorted(name.replace("/", "\\") for name in pins()["embedding_model"]["files"]))
    if f'#define E5Files "{e5_files}"' not in script:
        raise SystemExit("AITutor.iss and pins/runtime.json list different E5 files.")

    config = payload / "config"
    config.mkdir(exist_ok=True)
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
    for relative in PRUNE_DIRS:
        shutil.rmtree(payload / relative, ignore_errors=True)
    site = payload / "python" / "Lib" / "site-packages"
    for library in site.rglob("*.lib"):  # link-time import libraries
        library.unlink()
    for junk in [*payload.rglob("__pycache__"), *payload.rglob(".DS_Store")]:
        shutil.rmtree(junk) if junk.is_dir() else junk.unlink()

    # The app folder is read-only to students, so Python can never write .pyc files there;
    # Hash-based .pyc files stay valid however the installer sets file times.
    compiled = subprocess.run(
        [str(build_python()), "-m", "compileall", "-q", "-j", "0",
         "--invalidation-mode", "unchecked-hash", str(payload / "python" / "Lib")],
        text=True, capture_output=True, check=False)  # a few unparsable files are expected
    failures = [line for line in compiled.stdout.splitlines() if "Error" in line]
    log(f"compiled .pyc files ({len(failures)} source files could not be compiled, left as .py)")

    missing = [relative for relative in EXPECTED_FILES if not (payload / relative).is_file()]
    if missing:
        raise SystemExit(f"The payload is missing {', '.join(missing)}.")

    # The installer's free-space check needs the installed size (the redistributable stays out).
    build_json = payload / "config" / "build.json"
    build = json.loads(build_json.read_text(encoding="utf-8"))
    installed = sum(p.stat().st_size for p in payload.rglob("*")
                    if p.is_file() and p.parts[len(payload.parts)] != "redist")
    build["payload_mb"] = round(installed / 1048576)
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
    parser.add_argument("--ollama-store", type=Path,
                        help="an Ollama model store to reuse verified blobs from, such as "
                             "~/.ollama/models, instead of downloading them; only read")
    parser.add_argument("--only", nargs="+", choices=STEPS, help="run just these steps")
    parser.add_argument("--skip", nargs="+", choices=STEPS, default=[], help="skip these steps")
    args = parser.parse_args()

    need("uv")
    payload, cache = args.out.resolve(), args.cache.resolve()
    payload.mkdir(parents=True, exist_ok=True)
    store = args.ollama_store.expanduser().resolve() if args.ollama_store else None
    started = time.monotonic()
    for step in STEPS:
        if step in args.skip or (args.only and step not in args.only):
            continue
        log(f"--- {step}")
        if step == "models":
            step_models(payload, cache, store)
        else:
            globals()[f"step_{step}"](payload, cache)
    log(f"done in {(time.monotonic() - started) / 60:.1f} min: {payload}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
