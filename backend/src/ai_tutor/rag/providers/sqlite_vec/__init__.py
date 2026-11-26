"""Transactional SQLite/sqlite-vec knowledge base with an injected embedding port."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

import sqlite_vec

from ai_tutor.common.errors import IndexUnavailable, IngestionCancelled, TutorError
from ai_tutor.common.logs import log_event
from ai_tutor.guardrails import curriculum_version, curriculum_words
from ai_tutor.rag import Chunk, EmbeddingModel, IngestedBook, pack_f32
from ai_tutor.rag.chunking import ParsedDocument, chunk_document
from ai_tutor.rag.config import RagSettings

logger = logging.getLogger(__name__)


class SqliteVecKnowledgeBase:
    def __init__(
        self, db_path: Path | None = None, embedding: EmbeddingModel | None = None,
    ) -> None:
        if embedding is None:
            from ai_tutor.rag.providers.e5 import E5Embedding

            embedding = E5Embedding(RagSettings.from_env().model_path)
        self.embedding = embedding
        self._db_path = db_path or RagSettings.from_env().db_path
        self._lock = RLock()
        self._db: sqlite3.Connection | None = None

    def _connect(self) -> sqlite3.Connection:
        if self._db is not None:
            return self._db
        conn: sqlite3.Connection | None = None
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self._db_path), check_same_thread=False, timeout=30)
            conn.row_factory = sqlite3.Row
            conn.enable_load_extension(True)
            try:
                sqlite_vec.load(conn)
            finally:
                conn.enable_load_extension(False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._init_schema(conn)
            self._db = conn
            return conn
        except TutorError:
            if conn is not None:
                conn.close()
            raise
        except (sqlite3.Error, OSError, AttributeError) as exc:
            if conn is not None:
                conn.close()
            raise IndexUnavailable(
                f"Cannot open sqlite-vec index at {self._db_path}: {exc}. "
                "Run uv sync and check the database location and SQLite extension support."
            ) from exc

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS books (
                book_id TEXT PRIMARY KEY, title TEXT NOT NULL, grade INTEGER NOT NULL,
                subject TEXT NOT NULL, page_count INTEGER NOT NULL, chunk_count INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL,
                warnings TEXT NOT NULL DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS idx_books_grade_subject ON books(grade, subject, status);
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id TEXT NOT NULL REFERENCES books(book_id) ON DELETE CASCADE,
                ordinal INTEGER NOT NULL, chapter TEXT NOT NULL, heading TEXT NOT NULL,
                kind TEXT NOT NULL, page_start INTEGER NOT NULL, page_end INTEGER NOT NULL,
                text TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_book ON chunks(book_id, ordinal);
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            -- The curriculum words each book uses (guardrails/curriculum.py), by family name: an
            -- answer may use the ones some book of the student's class uses.
            CREATE TABLE IF NOT EXISTS book_curriculum_words (
                book_id TEXT NOT NULL REFERENCES books(book_id) ON DELETE CASCADE,
                word TEXT NOT NULL,
                PRIMARY KEY (book_id, word)
            );
            -- Which book text those words were read from: the word list's version and the
            -- book's first chunk id. Chunk ids are never reused, so a book ingested again by a
            -- build that doesn't record words (an older installer) no longer matches, and is
            -- read again at the next start. A book with no curriculum words has a row here too.
            CREATE TABLE IF NOT EXISTS book_curriculum_read (
                book_id TEXT PRIMARY KEY REFERENCES books(book_id) ON DELETE CASCADE,
                version TEXT NOT NULL,
                first_chunk INTEGER NOT NULL
            );
        """)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(books)")}
        if "warnings" not in columns:
            conn.execute("ALTER TABLE books ADD COLUMN warnings TEXT NOT NULL DEFAULT '[]'")
        expected = {
            "embedding_model": self.embedding.model_id,
            "embedding_dimensions": str(self.embedding.dimensions),
            "schema_version": "1",
        }
        existing = dict(conn.execute("SELECT key, value FROM meta"))
        if existing and any(existing.get(key) != value for key, value in expected.items()):
            raise TutorError(
                "EMBEDDING_MODEL_MISMATCH",
                "The library was embedded with a different model or schema. "
                "Rebuild it with intfloat/multilingual-e5-small before retrieval.",
            )
        vector_schema = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'chunk_vectors'",
        ).fetchone()
        if vector_schema and "USING vec0" not in vector_schema["sql"]:
            raise IndexUnavailable(
                "chunk_vectors is a plain fallback table, not a sqlite-vec index. "
                "Back up the database and re-ingest its books into a new AITUTOR_DB_PATH."
            )
        if not existing and conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]:
            raise TutorError(
                "EMBEDDING_MODEL_MISMATCH",
                "The existing library has no embedding provenance. Back it up and re-ingest "
                "into a new AITUTOR_DB_PATH; unverified vectors cannot be searched safely.",
            )
        conn.execute(f"""
            CREATE VIRTUAL TABLE IF NOT EXISTS chunk_vectors USING vec0(
                chunk_id INTEGER PRIMARY KEY,
                grade INTEGER PARTITION KEY,
                subject TEXT,
                embedding FLOAT[{self.embedding.dimensions}] distance_metric=cosine
            )
        """)
        conn.executemany("INSERT OR IGNORE INTO meta VALUES (?, ?)", expected.items())
        conn.commit()
        _refresh_curriculum_words(conn)
        _flush_wal(conn)

    def initialize(self) -> None:
        with self._lock:
            self._connect()

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def retrieve(
        self, query: str, grade: int, subject: str | None, k: int = 4, max_distance: float = 0.9,
    ) -> list[Chunk]:
        if not query.strip() or not 1 <= k <= 100 or not 0 <= max_distance <= 2:
            raise ValueError("Query, k (1-100), and cosine distance (0-2) must be valid.")
        started = time.perf_counter()
        vector = self.embedding.embed_queries([query])[0]
        embedded = time.perf_counter()
        try:
            with self._lock:
                # The lock is shared with ingestion, which holds it while writing a book.
                locked = time.perf_counter()
                subject_filter = "" if subject is None else "AND subject = ?"
                parameters: list[object] = [pack_f32(vector), grade]
                if subject is not None:
                    parameters.append(subject)
                nearest = self._connect().execute("""
                    SELECT c.id, c.book_id, b.title, b.grade, b.subject, c.chapter, c.heading,
                           c.page_start, c.page_end, c.text, v.distance
                    FROM (
                        SELECT chunk_id, distance FROM chunk_vectors
                        WHERE embedding MATCH ? AND grade = ? """ + subject_filter + """ AND k = ?
                    ) v
                    JOIN chunks c ON c.id = v.chunk_id
                    JOIN books b ON b.book_id = c.book_id
                    WHERE b.status = 'active'
                    ORDER BY v.distance
                """, (*parameters, k)).fetchall()
            # Cut off here rather than in SQL, so the log shows how close the rejected ones came.
            rows = [row for row in nearest if row["distance"] <= max_distance]
            log_event(
                logger,
                "rag.searched",
                grade=grade,
                subject=subject,
                k=k,
                max_distance=max_distance,
                distances=[round(row["distance"], 3) for row in nearest],
                chunks=len(rows),
                embed_ms=_ms(started, embedded),
                lock_wait_ms=_ms(embedded, locked),
                search_ms=_ms(locked, time.perf_counter()),
            )
            return [Chunk(
                chunk_id=row["id"], book_id=row["book_id"], title=row["title"],
                grade=row["grade"], subject=row["subject"], chapter=row["chapter"],
                heading=row["heading"], page_start=row["page_start"], page_end=row["page_end"],
                text=row["text"], distance=row["distance"],
            ) for row in rows]
        except sqlite3.Error as exc:
            raise IndexUnavailable(f"Vector retrieval failed: {exc}") from exc

    def ingest_document(
        self, parsed_doc: dict[str, Any], book_id: str, title: str, grade: int, subject: str,
        *, cancelled: Callable[[], bool] = lambda: False,
        progress: Callable[[int, int], None] = lambda done, total: None,
    ) -> IngestedBook:
        doc = ParsedDocument.model_validate(parsed_doc)
        chunks = chunk_document(parsed_doc)
        vectors: list[list[float]] = []
        for start in range(0, len(chunks), 16):
            if cancelled():
                raise IngestionCancelled()
            batch = chunks[start:start + 16]
            embedded = self.embedding.embed_documents([chunk.text for chunk in batch])
            if len(embedded) != len(batch) or any(
                len(vector) != self.embedding.dimensions for vector in embedded
            ):
                raise IndexUnavailable("Embedding provider returned an invalid batch shape.")
            vectors.extend(embedded)
            progress(len(vectors), len(chunks))
        if cancelled():
            raise IngestionCancelled()
        words = curriculum_words(chunk.text for chunk in chunks)
        try:
            with self._lock:
                conn = self._connect()
                # Everything becomes visible together. Failures preserve any previous book.
                with conn:
                    conn.execute("""
                        DELETE FROM chunk_vectors WHERE chunk_id IN
                        (SELECT id FROM chunks WHERE book_id = ?)
                    """, (book_id,))
                    conn.execute("DELETE FROM chunks WHERE book_id = ?", (book_id,))
                    conn.execute("""
                        INSERT INTO books
                        (book_id, title, grade, subject, page_count, chunk_count, status, created_at, warnings)
                        VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)
                        ON CONFLICT(book_id) DO UPDATE SET
                        title=excluded.title, grade=excluded.grade, subject=excluded.subject,
                        page_count=excluded.page_count, chunk_count=excluded.chunk_count,
                        status='active', warnings=excluded.warnings
                    """, (book_id, title, grade, subject, doc.page_count, len(chunks),
                          datetime.now(UTC).isoformat(), json.dumps(doc.warnings)))
                    for chunk, vector in zip(chunks, vectors, strict=True):
                        if cancelled():
                            raise IngestionCancelled()
                        cursor = conn.execute("""
                            INSERT INTO chunks
                            (book_id, ordinal, chapter, heading, kind, page_start, page_end, text)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """, (book_id, chunk.ordinal, chunk.chapter, chunk.heading, chunk.kind,
                              chunk.page_start, chunk.page_end, chunk.text))
                        conn.execute("""
                            INSERT INTO chunk_vectors (chunk_id, grade, subject, embedding)
                            VALUES (?, ?, ?, ?)
                        """, (cursor.lastrowid, grade, subject, pack_f32(vector)))
                    _record_curriculum_words(conn, book_id, words)
                _flush_wal(conn)
            logger.info("Indexed book %s with %d passages", book_id, len(chunks))
            return IngestedBook(
                book_id, title, grade, subject, doc.page_count, len(chunks), doc.warnings,
            )
        except sqlite3.Error as exc:
            raise IndexUnavailable(f"Book indexing failed and was rolled back: {exc}") from exc

    def curriculum_words(self, grade: int) -> frozenset[str]:
        """The curriculum words some active book of this class uses (guardrails/curriculum.py).
        Per class: a Class 8 answer may not use a word only the Class 10 books teach."""
        try:
            with self._lock:
                rows = self._connect().execute("""
                    SELECT DISTINCT w.word FROM book_curriculum_words w
                    JOIN books b ON b.book_id = w.book_id
                    WHERE b.grade = ? AND b.status = 'active'
                """, (grade,)).fetchall()
            return frozenset(row["word"] for row in rows)
        except sqlite3.Error as exc:
            raise IndexUnavailable(f"Reading the curriculum words failed: {exc}") from exc

    def delete_book(self, book_id: str) -> None:
        try:
            with self._lock:
                conn = self._connect()
                with conn:
                    conn.execute("""
                        DELETE FROM chunk_vectors WHERE chunk_id IN
                        (SELECT id FROM chunks WHERE book_id = ?)
                    """, (book_id,))
                    conn.execute("DELETE FROM books WHERE book_id = ?", (book_id,))
                _flush_wal(conn)
        except sqlite3.Error as exc:
            raise IndexUnavailable(f"Book deletion failed: {exc}") from exc

    def list_books(self) -> list[dict[str, Any]]:
        try:
            with self._lock:
                rows = self._connect().execute("SELECT * FROM books ORDER BY created_at DESC").fetchall()
            return [{**dict(row), "warnings": json.loads(row["warnings"])} for row in rows]
        except sqlite3.Error as exc:
            raise IndexUnavailable(f"Book listing failed: {exc}") from exc


def _refresh_curriculum_words(conn: sqlite3.Connection) -> None:
    """Reads again every book whose curriculum words weren't read from its current text with
    the current word list: all of them when the list changed, a book ingested by a build that
    doesn't record words, and one from before the table existed."""
    version = curriculum_version()
    stale = [row["book_id"] for row in conn.execute("""
        SELECT b.book_id FROM books b
        LEFT JOIN (SELECT book_id, MIN(id) AS first_chunk FROM chunks GROUP BY book_id) c
            ON c.book_id = b.book_id
        LEFT JOIN book_curriculum_read r ON r.book_id = b.book_id
        WHERE r.book_id IS NULL OR r.version != ? OR r.first_chunk != COALESCE(c.first_chunk, 0)
    """, (version,))]
    if not stale:
        return
    started = time.perf_counter()
    with conn:
        for book_id in stale:
            texts = [row["text"] for row in conn.execute(
                "SELECT text FROM chunks WHERE book_id = ?", (book_id,)
            )]
            _record_curriculum_words(conn, book_id, curriculum_words(texts))
    log_event(
        logger, "rag.curriculum_words_read", books=len(stale),
        read_ms=_ms(started, time.perf_counter()),
    )


def _record_curriculum_words(conn: sqlite3.Connection, book_id: str, words: frozenset[str]) -> None:
    """Stores the words read from the book's chunks as they are now, inside the caller's
    transaction."""
    conn.execute("DELETE FROM book_curriculum_words WHERE book_id = ?", (book_id,))
    conn.executemany(
        "INSERT INTO book_curriculum_words (book_id, word) VALUES (?, ?)",
        [(book_id, word) for word in sorted(words)],
    )
    first = conn.execute("SELECT MIN(id) FROM chunks WHERE book_id = ?", (book_id,)).fetchone()[0]
    conn.execute(
        "INSERT OR REPLACE INTO book_curriculum_read (book_id, version, first_chunk) "
        "VALUES (?, ?, ?)",
        (book_id, curriculum_version(), first or 0),
    )


def _flush_wal(conn: sqlite3.Connection) -> None:
    """Moves everything written so far into the .db file and empties the -wal file beside it.

    A packaged backend can be killed without closing its connections, which leaves the -wal file
    behind. If someone then copies a new user-library.db over the old one, SQLite replays that
    stale log over the new file and the library reads as empty, with no error. Emptying the log
    after every write keeps the .db file the whole library whenever nothing is being written.
    """
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def _ms(start: float, end: float) -> int:
    return round((end - start) * 1000)
