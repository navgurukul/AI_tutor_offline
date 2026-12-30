-- Destructive rollback for migrations/20261222120000_tutor_updates.sql.
-- Before running this file, disable global updates and disable/remove the tutor-release Edge
-- Function. Edge Functions are external to PostgreSQL and are not removed by this transaction.
-- Dropping tutor_app_releases permanently deletes all published release metadata in this database.
-- Export/retain those rows separately first if they are required for audit or later restoration.

begin;

-- The table owns its constraints, RLS setting, grants, and tutor_app_releases_lookup index.
-- DROP TABLE removes those dependent objects without CASCADE.
drop table if exists public.tutor_app_releases;

alter table public.tutor_devices
  drop column if exists updates_enabled;

alter table public.tutor_settings
  drop column if exists updates_enabled;

commit;
