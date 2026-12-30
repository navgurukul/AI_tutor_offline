-- Local self-update tests (#149): a release row may also point at a file server on the laptop
-- itself (http://127.0.0.1 or http://localhost), as packaging/installer/local/publish-local.ps1
-- writes. The updater downloads plain HTTP only from its own laptop and checks the signature and
-- SHA-256 either way, so such a row can never install anything unsigned: on any other laptop its
-- download just fails and is tried again later. Delete test rows when the test is done:
--   delete from tutor_app_releases where url like 'http://%';
-- Every other address must still be HTTPS.

alter table public.tutor_app_releases
  drop constraint if exists tutor_app_releases_url_check;

alter table public.tutor_app_releases
  add constraint tutor_app_releases_url_check
  check (url like 'https://%' or url ~ '^http://(127\.0\.0\.1|localhost)(:[0-9]{1,5})?/');
