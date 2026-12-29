-- Telemetry sync: a private bucket for each laptop's telemetry.db and export zips, and the
-- interval (every N turns) at which a laptop sends a zip. Laptops are the existing ones
-- (tutor_devices, tutor_device_tokens, from tutor-enroll); nothing about enrollment changes.
--
-- Objects are {device_id}/telemetry.db and {device_id}/export-{timestamp}.zip. The bucket is
-- private and has no storage policy: only the telemetry-sync Edge Function (service role) reads,
-- lists, deletes, or hands out signed upload URLs.

insert into storage.buckets (id, name, public)
values ('telemetry', 'telemetry', false)
on conflict (id) do update set public = false;

-- One row without a device is the global default; a row with a device overrides it for that laptop.
create table public.telemetry_sync_settings (
  device_id          uuid references public.tutor_devices on delete cascade,
  zip_every_n_turns  integer not null check (zip_every_n_turns >= 1)
);

create unique index telemetry_sync_settings_device
  on public.telemetry_sync_settings (device_id) where device_id is not null;
create unique index telemetry_sync_settings_global
  on public.telemetry_sync_settings ((true)) where device_id is null;

insert into public.telemetry_sync_settings (device_id, zip_every_n_turns) values (null, 20);

-- Row level security on, no policy: the anon and authenticated roles see nothing.
alter table public.telemetry_sync_settings enable row level security;
