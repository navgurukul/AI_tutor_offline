"""Add sample chats to the default profile, to check the history screens in development.

The tutor only reads the history for now (GET /api/v1/profiles/{profile_id}/sessions, then
/api/v1/sessions/{session_id}/turns), so these are the chats it shows. The default profile is
the one 0001_init.sql adds.

    uv run python -m ai_tutor.tools.seed_history [--path data/state.db]

Development only: migrations run on student laptops and never add chats. The chats have fixed
ids, so running it again changes nothing.
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from ai_tutor.rag.ports import Passage
from ai_tutor.storage.providers.sqlite.state import SqliteStateStore
from ai_tutor.tutor.sessions import (
    DEFAULT_PROFILE_ID,
    InputMode,
    PastTurn,
    PastTurnStatus,
    Session,
)

BACKEND = Path(__file__).resolve().parents[3]
MODEL = "ollama:qwen3.5:2b-q4_K_M"

MAGNETISM = Passage(
    chunk_id="seed-magnetism",
    text="A current-carrying wire produces a magnetic field around it.",
    book_id="cbse-2026-g10-science",
    title="Science, Class 10",
    grade=10,
    subject="science",
    chapter="Magnetic Effects of Electric Current",
    heading="Magnetic field and field lines",
    page_start=196,
    page_end=197,
    library="curated",
    distance=0.21,
)
LIGHT = Passage(
    chunk_id="seed-light",
    text="Light bends when it goes from one medium into another.",
    book_id="cbse-2026-g10-science",
    title="Science, Class 10",
    grade=10,
    subject="science",
    chapter="Light – Reflection and Refraction",
    heading="Refraction of light",
    page_start=148,
    page_end=148,
    library="curated",
    distance=0.18,
)

CONSTITUTION_QUESTION = (
    "Who wrote the Indian constitution and what are the fundamental duties of every citizen"
)

# (turn id, question, input mode, status, answer, sources, asked, ended)
SeedTurn = tuple[str, str, InputMode, PastTurnStatus, str | None, tuple[Passage, ...], str, str]

# (session id, created, turns)
CHATS: list[tuple[str, str, list[SeedTurn]]] = [
    (
        "5f0c2a9d1b7e4c3a8f6d2e1b0a9c8d7e",
        "2026-10-10T09:00:00+00:00",
        [
            (
                "1a2b3c4d5e6f40718293a4b5c6d7e8f9",
                "Why does a compass needle move near a wire carrying current?",
                "voice",
                "completed",
                (
                    "A wire carrying current makes a magnetic field around it. A compass needle "
                    "is a small magnet, so it turns to line up with that field.\n\nIf you "
                    "reverse the current, the field reverses and the needle swings the other way."
                ),
                (MAGNETISM,),
                "2026-10-10T09:00:00+00:00",
                "2026-10-10T09:00:03+00:00",
            ),
            (
                "2b3c4d5e6f7a4182a3b4c5d6e7f8091a",
                "What happens if I make the current stronger?",
                "text",
                "cancelled",  # stopped by the student partway through
                "A stronger current makes a stronger",
                (MAGNETISM,),
                "2026-10-10T09:02:28+00:00",
                "2026-10-10T09:02:30+00:00",
            ),
        ],
    ),
    (
        "3b8e1f0a6c2d4e9b8a7f5c3d1e0b2a4c",
        "2026-10-09T15:20:00+00:00",
        [
            (
                "3c4d5e6f7a8b4293b4c5d6e7f8091a2b",
                "Why does a pencil look bent in water?",
                "voice",
                "completed",
                (
                    "Light bends when it passes from water into air, because it travels at "
                    "different speeds in the two. This bending is called refraction.\n\nThe light "
                    "from the part of the pencil under water reaches your eye along a bent path, "
                    "so that part looks like it is in a different place."
                ),
                (LIGHT,),
                "2026-10-09T15:20:00+00:00",
                "2026-10-09T15:20:12+00:00",
            ),
        ],
    ),
    (
        "7c1d9e3f5a2b4c6d8e0f1a3b5c7d9e2f",
        "2026-10-08T11:45:00+00:00",
        [
            (
                "4d5e6f7a8b9c43a4c5d6e7f8091a2b3c",
                CONSTITUTION_QUESTION,
                "text",
                "completed",
                None,  # nothing in the textbooks was close enough
                (),
                "2026-10-08T11:45:00+00:00",
                "2026-10-08T11:45:03+00:00",
            ),
        ],
    ),
]


def seed(store: SqliteStateStore) -> int:
    """Adds the chats that aren't there yet. Returns how many it added."""
    added = 0
    for session_id, created, turns in CHATS:
        if store.session(session_id) is not None:
            continue
        created_at = datetime.fromisoformat(created)
        last = datetime.fromisoformat(turns[-1][-1])
        store.add_session(
            Session(
                session_id, 10, "science", None, created_at, last, profile_id=DEFAULT_PROFILE_ID
            )
        )
        for seq, (turn_id, question, mode, status, answer, sources, asked, ended) in enumerate(
            turns, start=1
        ):
            store.add_turn(
                session_id,
                PastTurn(
                    turn_id,
                    seq,
                    question,
                    mode,
                    MODEL,
                    datetime.fromisoformat(asked),
                    status=status,
                    answer=answer,
                    sources=sources,
                    completed_at=datetime.fromisoformat(ended),
                ),
            )
        added += 1
    return added


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--path", default="data/state.db", help="relative to backend/")
    path = Path(parser.parse_args().path)
    path = path if path.is_absolute() else BACKEND / path
    store = SqliteStateStore(path)
    try:
        added = seed(store)
    finally:
        store.close()
    print(f"Added {added} sample chats to profile {DEFAULT_PROFILE_ID} in {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
