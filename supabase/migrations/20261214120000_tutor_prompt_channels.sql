-- Dev and prod versions of the online prompt, in the same tables (#79).
--
-- Developers store and try a changed prompt on the `dev` channel. A release tag on main has
-- GitHub Actions copy the dev version with the release's text to a new `prod` version, not live,
-- and the release installer asks for that version (tutor-prompt's min_version), so a prompt
-- reaches students with its release. Every row written before this migration is prod, and the
-- live v1 stays prod's live version: laptops that send no channel, which is every laptop installed
-- before this, get prod and see no change.

alter table public.tutor_prompt_versions
  add column channel text not null default 'prod' check (channel in ('dev', 'prod'));

comment on column public.tutor_prompt_versions.channel is
  'dev: stored by a developer to try. prod: stored by GitHub Actions from main.';

-- A version is still never edited, its channel included.
create or replace function public.tutor_prompt_versions_frozen()
returns trigger
language plpgsql
as $$
begin
  if (new.template_set, new.version, new.contract, new.channel, new.modules, new.parts,
      new.context, new.interactions, new.sha256)
     is distinct from
     (old.template_set, old.version, old.contract, old.channel, old.modules, old.parts,
      old.context, old.interactions, old.sha256) then
    raise exception 'tutor_prompt_versions: a version is never edited; insert a new version';
  end if;
  return new;
end;
$$;

-- One live version per template set, contract and channel.
alter table public.tutor_prompt_active
  add column channel text not null default 'prod' check (channel in ('dev', 'prod'));

alter table public.tutor_prompt_active drop constraint tutor_prompt_active_pkey;
alter table public.tutor_prompt_active add primary key (template_set, contract, channel);

-- The live version must be written for that contract and that channel: a dev version never goes
-- live for prod.
create or replace function public.tutor_prompt_active_check()
returns trigger
language plpgsql
as $$
begin
  if not exists (
    select 1 from public.tutor_prompt_versions v
    where v.template_set = new.template_set and v.version = new.version
      and v.contract = new.contract and v.channel = new.channel
  ) then
    raise exception 'tutor_prompt_active: version % of % is not a % version for contract %',
      new.version, new.template_set, new.channel, new.contract;
  end if;
  new.updated_at := now();
  return new;
end;
$$;
