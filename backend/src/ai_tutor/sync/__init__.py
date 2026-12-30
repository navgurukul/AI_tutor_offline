"""Sync telemetry to the project's Supabase: rows as they change, a full zip every N turns.

Started and stopped by the API's lifespan. It never blocks or breaks the tutor: it runs on its own
thread, reads the change queue inside telemetry.db (filled by SQLite triggers, so the turn pipeline
is untouched), and every failure is a retry.
"""

from ai_tutor.sync.worker import SyncWorker, start

__all__ = ["SyncWorker", "start"]
