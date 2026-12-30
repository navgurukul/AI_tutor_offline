-- Update channels, like the prompt's (#149): dev and prod.
--
-- A tag build on a main commit (installer-X.Y.Z) adds prod rows and builds installers that ask
-- for prod; a tag build on a dev commit (installer-X.Y.Z-devN) adds dev rows, and every other
-- installer asks for dev. tutor-release serves a laptop only its own channel's rows, so a dev
-- build never reaches a student's laptop. A laptop that sends no channel (every install before
-- this) is on prod.
--
-- The channel was 'all' (served) or 'pilot' (never served): 'all' becomes prod, 'pilot' dev.
-- The same version can be on both channels, so the unique key gains the channel.

alter table public.tutor_app_releases drop constraint if exists tutor_app_releases_channel_check;

update public.tutor_app_releases
  set channel = case channel when 'pilot' then 'dev' when 'all' then 'prod' else channel end;

alter table public.tutor_app_releases alter column channel set default 'prod';

alter table public.tutor_app_releases
  add constraint tutor_app_releases_channel_check check (channel in ('dev', 'prod'));

alter table public.tutor_app_releases
  drop constraint if exists tutor_app_releases_version_platform_variant_key;

alter table public.tutor_app_releases
  add constraint tutor_app_releases_version_platform_variant_channel_key
  unique (version, platform, variant, channel);
