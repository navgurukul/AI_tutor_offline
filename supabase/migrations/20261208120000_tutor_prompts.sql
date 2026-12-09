-- The online (DeepSeek) prompt, kept here so its wording can change without a new installer
-- (supabase/README.md, "Online prompt"). Laptops fetch the live version through tutor-prompt,
-- check it, keep it on disk, and use it for online answers. Without internet, or when anything
-- here is missing or wrong, they use the copy bundled in the app
-- (backend/src/ai_tutor/tutor/templates/<template_set>/). The offline (Ollama) prompt is never here.
--
-- Only the fixed text is stored: what fills it for each question (the class, the excerpts, the
-- conversation, the student's profile) is filled on the laptop and never leaves it this way.
-- Rows are written by ai_tutor.tools.publish_prompt from the repository's template folder, so Git
-- and this table hold the same text. Row level security is on with no policies: only the Edge
-- Functions (service role key) and the dashboard read or write these tables.

-- One row per version of a template set. A version is never edited: a change is a new row, and
-- going back is pointing tutor_prompt_active at an older one.
create table public.tutor_prompt_versions (
  template_set  text not null,              -- the folder name, such as 'deepseek-v2'
  version       integer not null check (version > 0),
  -- What the app must understand to use this version: the fields it fills ({excerpts} ...), the
  -- reply types and the markers it reads (<<<APP, <<<SUPPORT>>>). The app says which contract it
  -- has (tutor/remote_prompts.py PROMPT_CONTRACT) and is only ever given a version of that one.
  -- Wording-only changes keep the contract; a change that needs new app code takes a new one.
  contract      integer not null check (contract > 0),
  -- The system message's parts in order; '@interactions' is where every reply type goes.
  modules       text[] not null check (cardinality(modules) > 0),
  parts         jsonb not null check (jsonb_typeof(parts) = 'object'),        -- name -> text
  context       text not null,              -- the per-question layout, with its {fields}
  interactions  jsonb not null check (jsonb_typeof(interactions) = 'object'), -- reply type -> text
  -- SHA-256 of the content as the script wrote it. The laptop checks it, so a row edited by
  -- hand in the dashboard is refused, and the laptop keeps its last good copy.
  sha256        text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  notes         text not null default '',   -- what changed, for the people reading this table
  created_at    timestamptz not null default now(),
  primary key (template_set, version)
);

alter table public.tutor_prompt_versions enable row level security;

-- Versions are kept as written: only their notes may change afterwards.
create function public.tutor_prompt_versions_frozen()
returns trigger
language plpgsql
as $$
begin
  if (new.template_set, new.version, new.contract, new.modules, new.parts, new.context,
      new.interactions, new.sha256)
     is distinct from
     (old.template_set, old.version, old.contract, old.modules, old.parts, old.context,
      old.interactions, old.sha256) then
    raise exception 'tutor_prompt_versions: a version is never edited; insert a new version';
  end if;
  return new;
end;
$$;

create trigger tutor_prompt_versions_frozen
  before update on public.tutor_prompt_versions
  for each row execute function public.tutor_prompt_versions_frozen();

-- Which version laptops get, per template set and contract. No row: laptops use their bundled
-- copy. Changing `version` reaches every laptop at its next check (tutor-prompt caches a minute,
-- laptops check at start and every few hours).
create table public.tutor_prompt_active (
  template_set  text not null,
  contract      integer not null,
  version       integer not null,
  updated_at    timestamptz not null default now(),
  primary key (template_set, contract),
  foreign key (template_set, version) references public.tutor_prompt_versions (template_set, version)
);

alter table public.tutor_prompt_active enable row level security;

-- The active version must be written for that contract.
create function public.tutor_prompt_active_check()
returns trigger
language plpgsql
as $$
begin
  if not exists (
    select 1 from public.tutor_prompt_versions v
    where v.template_set = new.template_set and v.version = new.version
      and v.contract = new.contract
  ) then
    raise exception 'tutor_prompt_active: version % of % is not written for contract %',
      new.version, new.template_set, new.contract;
  end if;
  new.updated_at := now();
  return new;
end;
$$;

create trigger tutor_prompt_active_check
  before insert or update on public.tutor_prompt_active
  for each row execute function public.tutor_prompt_active_check();
