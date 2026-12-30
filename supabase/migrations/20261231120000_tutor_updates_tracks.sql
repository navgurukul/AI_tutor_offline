-- Update tracks, like the prompt's channels (#149): dev and prod.
--
-- A tag build on a main commit (installer-X.Y.Z) adds prod rows and builds installers that ask
-- for prod; a tag build on a dev commit (installer-X.Y.Z-devN) adds dev rows, and every other
-- installer asks for dev. tutor-release serves a laptop only its own track's rows, so a dev build
-- never reaches a student's laptop. A laptop that sends no track (every install before this) is
-- on prod, and so is every row already here.
--
-- channel (pilot | all) is left as it is: within a track it is still who gets a release first,
-- for phase 2's pilot laptops. The same version can be on both tracks, so the unique key gains
-- the track.

alter table public.tutor_app_releases
  add column if not exists track text not null default 'prod';

alter table public.tutor_app_releases drop constraint if exists tutor_app_releases_track_check;
alter table public.tutor_app_releases
  add constraint tutor_app_releases_track_check check (track in ('dev', 'prod'));

alter table public.tutor_app_releases
  drop constraint if exists tutor_app_releases_version_platform_variant_key;
alter table public.tutor_app_releases
  drop constraint if exists tutor_app_releases_version_platform_variant_track_key;
alter table public.tutor_app_releases
  add constraint tutor_app_releases_version_platform_variant_track_key
  unique (version, platform, variant, track);
