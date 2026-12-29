"""Sync telemetry to the project's Supabase: the database after new turns, a full zip every N turns.

Started and stopped by the API's lifespan. It never blocks or breaks the tutor: it runs on its own
thread, reads a snapshot (`VACUUM INTO`, never the live WAL file), and every failure is a retry.
"""

from ai_tutor.sync.worker import SyncWorker, start

__all__ = ["SyncWorker", "start"]
