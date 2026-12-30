"""What a build makes for MITRA's updates (#149): the public key in the version's config folder,
the app package with its manifest, release.json per variant, and their signatures."""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "backend" / "tools" / "payload"))
import build_payload as payload

PUBLIC_KEY = base64.b64encode(bytes(range(32))).decode()


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(payload.Target, "name", "windows")
    monkeypatch.setattr(payload, "app_version", lambda: "1.2.0")
    monkeypatch.setattr(payload, "runtime_id", lambda: "abc123def456")
    monkeypatch.delenv("AITUTOR_MIN_SUPPORTED_VERSION", raising=False)


def built(root: Path) -> Path:
    """A payload whose app-1.2.0 folder has a few files, as the earlier steps leave it."""
    app = root / "payload" / "app-1.2.0"
    for relative, text in {
        "web/index.html": "<!doctype html>",
        "launcher/aitutor_launcher.py": "print('hi')",
        "config/app.json": '{"version": "1.2.0"}',
        "config/build.json": '{"commit": "1d64d1c"}',
        "config/manifest.json": '{"files": 4}',
    }.items():
        (app / relative).parent.mkdir(parents=True, exist_ok=True)
        (app / relative).write_text(text, encoding="utf-8")
    (root / "payload" / "python").mkdir()
    (root / "payload" / "python" / "python.exe").write_bytes(b"MZ")
    return root / "payload"


def test_the_public_key_lands_in_the_version_config(tmp_path: Path) -> None:
    payload.write_release_key(tmp_path, f" {PUBLIC_KEY}\n")

    assert json.loads((tmp_path / "release_key.json").read_text(encoding="utf-8")) == {
        "ed25519_public_key": PUBLIC_KEY}


def test_without_the_variable_there_is_no_key_file(tmp_path: Path) -> None:
    (tmp_path / "release_key.json").write_text("{}", encoding="utf-8")  # a reused --out

    payload.write_release_key(tmp_path, "")

    assert not (tmp_path / "release_key.json").exists()


@pytest.mark.parametrize("bad", ["not base64!", base64.b64encode(b"short").decode()])
def test_a_key_that_is_not_32_bytes_stops_the_build(tmp_path: Path, bad: str) -> None:
    with pytest.raises(SystemExit, match="32-byte"):
        payload.write_release_key(tmp_path, bad)


def test_the_app_package_is_the_version_folder_with_its_manifest(windows, tmp_path: Path) -> None:
    source = built(tmp_path)
    out = tmp_path / "release"

    payload.step_release(source, tmp_path / "cache", out)

    package = out / "AITutor-app-1.2.0-1d64d1c-windows.zip"
    app = source / "app-1.2.0"
    with zipfile.ZipFile(package) as archive:
        names = archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
        assert all(archive.read(name) == (app / name).read_bytes()
                   for name in names if name != "manifest.json")
    files = sorted(p.relative_to(app).as_posix() for p in app.rglob("*") if p.is_file())
    assert sorted(names) == sorted(["manifest.json", *files])  # nothing outside app-1.2.0
    assert manifest == {"files": {name: hashlib.sha256((app / name).read_bytes()).hexdigest()
                                  for name in files}}


def test_release_json_per_variant_describes_the_zip(windows, tmp_path: Path) -> None:
    out = tmp_path / "release"
    payload.step_release(built(tmp_path), tmp_path / "cache", out)
    package = out / "AITutor-app-1.2.0-1d64d1c-windows.zip"

    for variant in ("online", "lite"):
        text = (out / f"release-{variant}.json").read_text(encoding="utf-8")
        assert "\n" not in text and " " not in text  # one line: what is signed is pasted
        assert json.loads(text) == {
            "version": "1.2.0", "platform": "windows", "variant": variant,
            "runtime_id": "abc123def456",
            "sha256": hashlib.sha256(package.read_bytes()).hexdigest(),
            "size_bytes": package.stat().st_size, "min_supported_version": "1.0.0"}


def test_min_supported_version_comes_from_the_environment(
    windows, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AITUTOR_MIN_SUPPORTED_VERSION", "1.1.0")
    out = tmp_path / "release"
    payload.step_release(built(tmp_path), tmp_path / "cache", out)

    assert json.loads((out / "release-lite.json").read_text())["min_supported_version"] == "1.1.0"
    monkeypatch.setenv("AITUTOR_MIN_SUPPORTED_VERSION", "1.1")
    with pytest.raises(SystemExit, match="1.2.3"):
        payload.step_release(built(tmp_path / "again"), tmp_path / "cache", out)


def test_the_package_never_goes_inside_the_payload(windows, tmp_path: Path) -> None:
    source = built(tmp_path)
    with pytest.raises(SystemExit, match="inside the payload"):
        payload.step_release(source, tmp_path / "cache", source / "release")


def test_a_release_dir_holding_the_payload_is_refused(windows, tmp_path: Path) -> None:
    source = built(tmp_path)  # tmp_path/payload
    for out in (tmp_path, tmp_path.parent):  # --release-dir build, or .
        with pytest.raises(SystemExit, match="holds the payload"):
            payload.step_release(source, tmp_path / "cache", out)
    assert (source / "app-1.2.0" / "web" / "index.html").is_file()


def test_a_release_dir_holding_other_files_is_refused(windows, tmp_path: Path) -> None:
    out = tmp_path / "release"
    out.mkdir()
    (out / "notes.txt").write_text("keep me", encoding="utf-8")

    with pytest.raises(SystemExit, match="other files"):
        payload.step_release(built(tmp_path), tmp_path / "cache", out)
    assert (out / "notes.txt").is_file()


def test_an_earlier_package_in_the_release_dir_is_replaced(windows, tmp_path: Path) -> None:
    out = tmp_path / "release"
    out.mkdir()
    for name in ("AITutor-app-1.1.0-aaaaaaa-windows.zip", "release-lite.json",
                 "release-lite.json.sig"):
        (out / name).write_text("old", encoding="utf-8")

    payload.step_release(built(tmp_path), tmp_path / "cache", out)

    assert sorted(p.name for p in out.iterdir()) == [
        "AITutor-app-1.2.0-1d64d1c-windows.zip", "release-lite.json", "release-online.json"]


def test_a_mac_payload_makes_no_package(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(payload.Target, "name", "macos")
    payload.step_release(tmp_path / "payload", tmp_path / "cache", tmp_path / "release")
    assert not (tmp_path / "release").exists()


def test_the_signature_verifies_with_the_public_half(
    windows, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ed25519 = pytest.importorskip(
        "cryptography.hazmat.primitives.asymmetric.ed25519",
        reason="cryptography joins the backend's dependencies with #149's updater (step 3)")
    import release_key

    private = ed25519.Ed25519PrivateKey.generate()
    secret = base64.b64encode(private.private_bytes_raw()).decode()
    public = release_key.public_half(private)
    out = tmp_path / "release"
    payload.step_release(built(tmp_path), tmp_path / "cache", out)
    files = [out / "release-online.json", out / "release-lite.json"]

    assert release_key.sign(files, {}) == 0  # no secret: a warning, nothing signed
    assert "::warning::" in capsys.readouterr().out
    assert not list(out.glob("*.sig"))
    other = release_key.public_half(ed25519.Ed25519PrivateKey.generate())
    assert release_key.sign(files, {"AITUTOR_RELEASE_SIGNING_KEY": secret,
                                    "AITUTOR_RELEASE_PUBLIC_KEY": other}) == 1
    assert release_key.sign(files, {"AITUTOR_RELEASE_SIGNING_KEY": secret,
                                    "AITUTOR_RELEASE_PUBLIC_KEY": public}) == 0

    key = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(public))
    for path in files:
        signature = (path.parent / (path.name + ".sig")).read_text(encoding="ascii")
        key.verify(base64.b64decode(signature), path.read_bytes())  # raises if wrong
        assert len(signature) == 88 and signature.endswith("==")  # what Supabase's check allows
