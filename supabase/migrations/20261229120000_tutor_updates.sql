-- MITRA's self-updates (#149): the app packages laptops may install, and two off switches.
-- functions/tutor-release reads these; see README.md, "App updates". Adds columns and a table only:
-- every existing function keeps working unchanged.
--
-- Safe on a project where an earlier draft (20261222120000_tutor_updates.sql, never merged) was
-- applied: the switches it added are kept, and its tutor_app_releases, which has another shape and
-- held no real release, is replaced.

-- The off switch for every laptop. Off by default: nothing is offered until someone turns it on.
alter table public.tutor_settings
  add column if not exists updates_enabled boolean not null default false;

-- One laptop's off switch (a laptop that registered with tutor-enroll).
alter table public.tutor_devices
  add column if not exists updates_enabled boolean not null default true;

-- The earlier draft's table has no release_json: drop it, to be made again below.
do $$
begin
  if to_regclass('public.tutor_app_releases') is not null and not exists (
      select 1 from information_schema.columns
      where table_schema = 'public' and table_name = 'tutor_app_releases'
        and column_name = 'release_json') then
    drop table public.tutor_app_releases;
  end if;
end $$;

-- One row per app package. release_json is the exact text CI signed; signature is its Ed25519
-- signature (base64). The laptop checks the signature with the public key in its own app folder,
-- so a wrong row can only keep a laptop from updating, never install something unsigned.
-- The columns beside it are what the function decides with; the checks below keep them equal to
-- what release_json says ("is not distinct from", so a key missing from release_json fails too).
create table if not exists public.tutor_app_releases (
  release_id             uuid primary key default gen_random_uuid(),
  version                text not null check (version ~ '^\d+\.\d+\.\d+$'),
  platform               text not null check (platform in ('windows', 'macos')),
  variant                text not null check (variant in ('online', 'lite')),
  runtime_id             text not null check (runtime_id ~ '^[A-Za-z0-9._-]{1,64}$'),
  release_json           text not null,
  signature              text not null check (signature ~ '^[A-Za-z0-9+/]{86}==$'),
  url                    text not null check (url like 'https://%'),
  -- 0 is not live. Raise it step by step: 10, 50, 100. Which laptops are in is fixed per version.
  rollout_percent        integer not null default 0 check (rollout_percent between 0 and 100),
  paused                 boolean not null default false,
  -- Only 'all' is served until phase 2 brings a list of pilot laptops. required is stored for
  -- phase 2's "important update" screen; nothing reads it yet.
  channel                text not null default 'all' check (channel in ('pilot', 'all')),
  required               boolean not null default false,
  min_supported_version  text check (min_supported_version ~ '^\d+\.\d+\.\d+$'),
  notes                  text,
  published_at           timestamptz not null default now(),
  unique (version, platform, variant),
  check (jsonb_typeof(release_json::jsonb) = 'object'),
  check ((release_json::jsonb ->> 'version') is not distinct from version),
  check ((release_json::jsonb ->> 'platform') is not distinct from platform),
  check ((release_json::jsonb ->> 'variant') is not distinct from variant),
  check ((release_json::jsonb ->> 'runtime_id') is not distinct from runtime_id),
  -- "is true", since a missing key makes these NULL, which a check lets through.
  check (((release_json::jsonb ->> 'sha256') ~ '^[0-9a-f]{64}$') is true),
  check ((jsonb_typeof(release_json::jsonb -> 'size_bytes') = 'number') is true),
  check (nullif(release_json::jsonb ->> 'min_supported_version', '')
         is not distinct from min_supported_version)
);

create index if not exists tutor_app_releases_lookup
  on public.tutor_app_releases (platform, variant);

-- No policies: only the service role (the function, and a person in the dashboard) reads or
-- writes releases and the two switches.
alter table public.tutor_app_releases enable row level security;
revoke all on public.tutor_app_releases from public, anon, authenticated;
revoke update (updates_enabled) on public.tutor_settings from public, anon, authenticated;
revoke update (updates_enabled) on public.tutor_devices from public, anon, authenticated;
