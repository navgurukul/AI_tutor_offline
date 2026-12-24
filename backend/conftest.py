import os
from pathlib import Path

import pytest

# Telemetry's event registry is strict under test: an event or field it does not list raises.
os.environ.setdefault("AITUTOR_TELEMETRY_STRICT", "1")

from ai_tutor.telemetry import registry, runtime  # noqa: E402

runtime.state.strict = registry.strict_from_environment()
registry.install()


@pytest.fixture(autouse=True)
def _own_tutor_db(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Gives every test its own profiles, sessions and turns, never the real data/tutor.db.

    Kept out of tmp_path, which some tests use as the log directory and read file by file.
    """
    db_dir: Path = tmp_path_factory.mktemp("tutor-db")
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(db_dir / "tutor.db"))
