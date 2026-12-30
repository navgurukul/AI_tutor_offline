-- One telemetry sync row per laptop, keyed by device_id, and a separate one-row default.
--
-- Before: telemetry_sync_settings held the global default as its row without a device_id, and per-laptop
-- overrides as rows with one (20261229120000_telemetry_sync.sql). Now:
--
-- * telemetry_sync_defaults has exactly one row: the N a laptop gets when it is enrolled. It keeps the
--   value the old global row had.
-- * telemetry_sync_settings has one row for every laptop, device_id is its primary key, and the laptop's
--   N is its own: changing it changes that laptop only, and changing the default changes only laptops
--   enrolled afterwards (their row is copied from the default when they are created).
-- * A laptop that already exists gets a row now, with the default; a laptop with its own value keeps it.
-- * A row is made automatically for each new tutor_devices row (a trigger). If that ever fails it only
--   logs a warning: enrollment is never blocked, and the function falls back to the default for a laptop
--   without a row.
--
-- Written for a project that ran 20261229120000 as it is in Git, and also for one whose settings table
-- has an `id` column (as a primary key or not): it is dropped when present. Run once and never edit;
-- nothing here deletes a laptop's own value.

create table public.telemetry_sync_defaults (
  id                 boolean primary key default true check (id),   -- exactly one row
  zip_every_n_turns  integer not null check (zip_every_n_turns >= 1)
);

-- The current global value, or 20 when there is none.
insert into public.telemetry_sync_defaults (zip_every_n_turns)
select coalesce((select zip_every_n_turns from public.telemetry_sync_settings where device_id is null limit 1), 20);

-- Drop the global row, the old partial indexes, an `id` column if the table has one, and whatever primary
-- key it had (the one on `id`, which goes with the column anyway).
delete from public.telemetry_sync_settings where device_id is null;
drop index if exists public.telemetry_sync_settings_device;
drop index if exists public.telemetry_sync_settings_global;

do $$
declare
  v_pk text;
begin
  select conname into v_pk
  from pg_constraint
  where conrelid = 'public.telemetry_sync_settings'::regclass and contype = 'p';
  if v_pk is not null then
    execute format('alter table public.telemetry_sync_settings drop constraint %I', v_pk);
  end if;
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'public' and table_name = 'telemetry_sync_settings' and column_name = 'id'
  ) then
    alter table public.telemetry_sync_settings drop column id;
  end if;
end $$;

-- A laptop's own value is kept; if the table somehow holds two rows for one laptop, the larger N is kept.
delete from public.telemetry_sync_settings a
using public.telemetry_sync_settings b
where a.device_id = b.device_id
  and (a.zip_every_n_turns, a.ctid) < (b.zip_every_n_turns, b.ctid);

alter table public.telemetry_sync_settings alter column device_id set not null;
alter table public.telemetry_sync_settings add primary key (device_id);

-- Every laptop that has no row yet gets the default.
insert into public.telemetry_sync_settings (device_id, zip_every_n_turns)
select d.device_id, (select zip_every_n_turns from public.telemetry_sync_defaults)
from public.tutor_devices d
where not exists (select 1 from public.telemetry_sync_settings s where s.device_id = d.device_id);

-- A new laptop gets its row from the default as it is created. It can fail without a trace in the
-- enrollment: the exception is caught, so the laptop is registered all the same.
create function public.telemetry_sync_settings_for_new_device()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
  insert into public.telemetry_sync_settings (device_id, zip_every_n_turns)
  values (new.device_id, coalesce((select zip_every_n_turns from public.telemetry_sync_defaults), 20))
  on conflict (device_id) do nothing;
  return new;
exception when others then
  raise warning 'telemetry_sync_settings: no row made for device % (%)', new.device_id, sqlerrm;
  return new;
end;
$$;

create trigger telemetry_sync_settings_new_device
  after insert on public.tutor_devices
  for each row execute function public.telemetry_sync_settings_for_new_device();

revoke execute on function public.telemetry_sync_settings_for_new_device() from public, anon, authenticated;

-- Row level security on, no policy and no grant to anon or authenticated, on both tables.
alter table public.telemetry_sync_defaults enable row level security;
alter table public.telemetry_sync_settings enable row level security;
revoke all on public.telemetry_sync_defaults, public.telemetry_sync_settings from public, anon, authenticated;
