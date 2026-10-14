from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _own_tutor_db(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Gives every test its own profiles, sessions and turns, never the real data/tutor.db.

    Kept out of tmp_path, which some tests use as the log directory and read file by file.
    """
    db_dir: Path = tmp_path_factory.mktemp("tutor-db")
    monkeypatch.setenv("AITUTOR_TUTOR_DB_PATH", str(db_dir / "tutor.db"))
