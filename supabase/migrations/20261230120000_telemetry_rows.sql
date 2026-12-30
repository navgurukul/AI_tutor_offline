-- Telemetry rows in Postgres, per laptop: what the laptop's telemetry.db holds, as queryable tables.
--
-- A laptop used to upload its whole telemetry.db file. Now the telemetry-sync function applies the
-- changes the laptop queued (inserts, updates, deletes, the janitor's purges, a profile's deletion),
-- so each laptop's rows here mirror its own database. Laptops are the existing ones
-- (tutor_devices, tutor_device_tokens, from tutor-enroll); nothing about enrollment or chat changes.
--
-- * Every table has device_id (the laptop, from its token, never from the request) and source_id
--   (the laptop's database file: a database created anew gets a new one, so its rows never replace
--   or delete older ones), both in the primary key.
-- * Columns the laptop sends that a table does not have go into `extra` (jsonb).
-- * No chat text, tokens or folder paths: the laptop sends none, and these tables have no column for them.
-- * Row level security is on with no policy, and nothing is granted to anon or authenticated: only the
--   Edge Function (service_role) reads or writes. The files from the old telemetry.db upload stay in
--   the storage bucket; they are removed by hand, after the rollout (backend/src/ai_tutor/tools/
--   cleanup_legacy_telemetry.py), never by this migration.
--
-- Safe to apply before the function and the app are deployed: older apps keep uploading what they did.

-- One row per laptop database that has synced. last_batch_id orders its requests: a request whose
-- number is not above it is ignored, so one that was repeated or delayed on the network cannot undo
-- a later one. backfilled_at is when the laptop first had everything it held here (its queue was
-- sent whole), which is what makes its old telemetry.db copy redundant.
create table public.telemetry_sync_sources (
  device_id      uuid        not null references public.tutor_devices on delete cascade,
  source_id      uuid        not null,
  last_batch_id  bigint      not null default 0,
  first_seen_at  timestamptz not null default now(),
  last_sync_at   timestamptz,
  backfilled_at  timestamptz,
  primary key (device_id, source_id)
);

create table public.telemetry_turns (
  device_id          uuid   not null references public.tutor_devices on delete cascade,
  source_id          uuid   not null,
  turn_id            text   not null,
  session_id         text,
  profile_id         text,
  local_device_id    text,                 -- the install's own id (turns.device_id in SQLite)
  seq                bigint,
  started_ms         bigint,
  mode               text,
  answered_by        text,
  online_attempted   bigint,
  online_error_code  text,
  fallback_reason    text,
  model              text,
  model_chain        text,
  status             text,
  error_code         text,
  failed_stage       text,
  interaction        text,
  template_set       text,
  question_chars     bigint,
  answer_chars       bigint,
  history_messages   bigint,
  history_chars      bigint,
  history_truncated  bigint,
  passages_found     bigint,
  passages_sent      bigint,
  context_chars      bigint,
  retrieval_ms       bigint,
  top1_distance      double precision,
  memories_injected  bigint,
  memory_chars       bigint,
  prompt_build_ms    bigint,
  prompt_tokens      bigint,
  completion_tokens  bigint,
  cache_hit_tokens   bigint,
  ttft_ms            bigint,
  prefill_ms         bigint,
  generation_ms      bigint,
  load_ms            bigint,
  total_ms           bigint,
  tokens_per_sec     double precision,
  guardrail_input    text,
  guardrail_output   text,
  extra              jsonb  not null default '{}',
  synced_at          timestamptz not null default now(),
  primary key (device_id, source_id, turn_id)
);

create table public.telemetry_sessions (
  device_id        uuid   not null references public.tutor_devices on delete cascade,
  source_id        uuid   not null,
  session_id       text   not null,
  profile_id       text,
  local_device_id  text,
  created_ms       bigint,
  class            bigint,
  subject          text,
  language         text,
  extra            jsonb  not null default '{}',
  synced_at        timestamptz not null default now(),
  primary key (device_id, source_id, session_id)
);

create table public.telemetry_events (
  device_id     uuid   not null references public.tutor_devices on delete cascade,
  source_id     uuid   not null,
  event_id      bigint not null,
  ts_ms         bigint,
  level         text,
  event         text,
  profile_id    text,
  session_id    text,
  turn_id       text,
  request_id    text,
  payload       text,                 -- as the laptop wrote it, valid JSON or not
  payload_json  jsonb,                -- the same, only when it is valid JSON
  extra         jsonb  not null default '{}',
  synced_at     timestamptz not null default now(),
  primary key (device_id, source_id, event_id)
);

create table public.telemetry_retrieval_hits (
  device_id       uuid   not null references public.tutor_devices on delete cascade,
  source_id       uuid   not null,
  turn_id         text   not null,
  rank            bigint not null,
  chunk_id        text,
  book_id         text,
  distance        double precision,
  sent_in_prompt  bigint,
  extra           jsonb  not null default '{}',
  synced_at       timestamptz not null default now(),
  primary key (device_id, source_id, turn_id, rank)
);

create table public.telemetry_turn_memory_used (
  device_id   uuid   not null references public.tutor_devices on delete cascade,
  source_id   uuid   not null,
  turn_id     text   not null,
  memory_id   text   not null,
  extra       jsonb  not null default '{}',
  synced_at   timestamptz not null default now(),
  primary key (device_id, source_id, turn_id, memory_id)
);

create index telemetry_turns_device_time      on public.telemetry_turns (device_id, started_ms);
create index telemetry_turns_device_profile   on public.telemetry_turns (device_id, profile_id);
create index telemetry_turns_device_session   on public.telemetry_turns (device_id, session_id);
create index telemetry_sessions_device_time   on public.telemetry_sessions (device_id, created_ms);
create index telemetry_sessions_device_profile on public.telemetry_sessions (device_id, profile_id);
create index telemetry_events_device_time     on public.telemetry_events (device_id, ts_ms);
create index telemetry_events_device_turn     on public.telemetry_events (device_id, turn_id);
create index telemetry_events_device_session  on public.telemetry_events (device_id, session_id);
create index telemetry_events_device_profile  on public.telemetry_events (device_id, profile_id);
create index telemetry_retrieval_hits_device  on public.telemetry_retrieval_hits (device_id, turn_id);
create index telemetry_turn_memory_used_device on public.telemetry_turn_memory_used (device_id, turn_id);
create index telemetry_sync_sources_backfilled on public.telemetry_sync_sources (backfilled_at);

alter table public.telemetry_sync_sources       enable row level security;
alter table public.telemetry_turns              enable row level security;
alter table public.telemetry_sessions           enable row level security;
alter table public.telemetry_events             enable row level security;
alter table public.telemetry_retrieval_hits     enable row level security;
alter table public.telemetry_turn_memory_used   enable row level security;

-- Each turn with the name of the laptop it came from, for the dashboard's SQL editor.
create view public.telemetry_turns_by_laptop
with (security_invoker = true)
as
select d.label as laptop_name,
       d.install_id,
       to_timestamp(t.started_ms / 1000.0) as started_at,
       t.*
from public.telemetry_turns t
join public.tutor_devices d on d.device_id = t.device_id;

-- The primary key (after device_id and source_id) of each table the laptop may send; null for any other.
create function public.telemetry_pk(p_table text)
returns text[]
language sql
immutable
as $$
  select case p_table
    when 'turns'            then array['turn_id']
    when 'sessions'         then array['session_id']
    when 'events'           then array['event_id']
    when 'retrieval_hits'   then array['turn_id', 'rank']
    when 'turn_memory_used' then array['turn_id', 'memory_id']
  end;
$$;

-- The hash a laptop keeps of a deleted profile's id (telemetry/purge.py digest), so the id itself
-- never has to be kept or sent.
create function public.telemetry_digest(p_profile_id text)
returns text
language sql
immutable
as $$
  select encode(sha256(convert_to('ai-tutor-profile:' || p_profile_id, 'UTF8')), 'hex');
$$;

-- The text as jsonb when it is valid JSON, else null. An invalid payload must not fail a batch.
create function public.telemetry_try_jsonb(p_text text)
returns jsonb
language plpgsql
immutable
as $$
begin
  if p_text is null then
    return null;
  end if;
  return p_text::jsonb;
exception when others then
  return null;
end;
$$;

-- Starts a request that changes rows: the laptop must be enabled (a laptop turned off while a
-- request was on its way is refused here too) and the source's row is locked, so requests for one
-- database apply one at a time, in the order the database decides. Returns the last number applied.
create function public.telemetry_begin(p_device_id uuid, p_source_id uuid)
returns bigint
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_last bigint;
begin
  perform 1 from public.tutor_devices where device_id = p_device_id and enabled for share;
  if not found then
    raise exception 'this laptop is turned off or unknown' using errcode = '42501';
  end if;
  insert into public.telemetry_sync_sources (device_id, source_id)
  values (p_device_id, p_source_id)
  on conflict do nothing;
  select last_batch_id into v_last
  from public.telemetry_sync_sources
  where device_id = p_device_id and source_id = p_source_id
  for update;
  return v_last;
end;
$$;

-- Applies one batch of changes of one laptop's database, all or none. p_ops is an array of
-- {"t": table, "op": "upsert" | "delete", "key": [...], "row": {...}}. device_id and source_id of a
-- row are always the arguments, whatever the row says. A batch whose number is not above the last
-- applied is ignored ('stale'). p_drained says the laptop's queue held nothing else: the laptop's
-- cloud copy then matches its database.
create function public.telemetry_apply_batch(
  p_device_id uuid, p_source_id uuid, p_batch_id bigint, p_ops jsonb, p_drained boolean default false
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_last    bigint;
  v_op      jsonb;
  v_table   text;
  v_target  text;
  v_pk      text[];
  v_key     jsonb;
  v_row     jsonb;
  v_known   text[];
  v_extra   jsonb;
  v_where   text;
  v_count   integer := 0;
begin
  if p_ops is null or jsonb_typeof(p_ops) <> 'array' then
    raise exception 'ops must be an array' using errcode = '22023';
  end if;
  v_last := public.telemetry_begin(p_device_id, p_source_id);
  if p_batch_id is null or p_batch_id <= v_last then
    return jsonb_build_object('status', 'stale', 'last_batch_id', v_last);
  end if;

  for v_op in select value from jsonb_array_elements(p_ops) loop
    v_table := v_op ->> 't';
    v_pk := public.telemetry_pk(v_table);
    if v_pk is null then
      raise exception 'unknown table' using errcode = '22023';
    end if;
    v_target := 'telemetry_' || v_table;
    if jsonb_typeof(v_op -> 'key') <> 'array' or jsonb_array_length(v_op -> 'key') <> cardinality(v_pk) then
      raise exception 'bad key' using errcode = '22023';
    end if;
    select jsonb_object_agg(v_pk[i], v_op -> 'key' -> (i - 1))
      into v_key
      from generate_subscripts(v_pk, 1) as i;
    select string_agg(format('t.%1$I = r.%1$I', c), ' and ') into v_where from unnest(v_pk) as c;

    -- an upsert replaces the row: delete, then insert
    execute format(
      'delete from public.%1$I t using jsonb_populate_record(null::public.%1$I, $3) r '
      'where t.device_id = $1 and t.source_id = $2 and %2$s', v_target, v_where
    ) using p_device_id, p_source_id, v_key;

    if v_op ->> 'op' = 'upsert' then
      v_row := v_op -> 'row';
      if v_row is null or jsonb_typeof(v_row) <> 'object' then
        raise exception 'bad row' using errcode = '22023';
      end if;
      select array_agg(attname::text) into v_known
        from pg_attribute
        where attrelid = format('public.%I', v_target)::regclass and attnum > 0 and not attisdropped;
      v_extra := coalesce(v_row -> 'extra', '{}'::jsonb);
      if jsonb_typeof(v_extra) <> 'object' then
        raise exception 'bad extra' using errcode = '22023';
      end if;
      -- what the table has no column for is kept, not lost
      v_extra := v_extra || coalesce(
        (select jsonb_object_agg(e.key, e.value) from jsonb_each(v_row) e where e.key <> all (v_known)),
        '{}'::jsonb
      );
      v_row := (v_row - 'device_id' - 'source_id' - 'synced_at' - 'extra')
               || v_key
               || jsonb_build_object('device_id', p_device_id, 'source_id', p_source_id,
                                     'extra', v_extra, 'synced_at', now());
      if v_table = 'events' then
        v_row := v_row || jsonb_build_object('payload_json', public.telemetry_try_jsonb(v_row ->> 'payload'));
      end if;
      execute format(
        'insert into public.%1$I select * from jsonb_populate_record(null::public.%1$I, $1)', v_target
      ) using v_row;
    elsif v_op ->> 'op' <> 'delete' then
      raise exception 'bad op' using errcode = '22023';
    end if;
    v_count := v_count + 1;
  end loop;

  update public.telemetry_sync_sources
  set last_batch_id = p_batch_id,
      last_sync_at = now(),
      backfilled_at = case when p_drained then coalesce(backfilled_at, now()) else backfilled_at end
  where device_id = p_device_id and source_id = p_source_id;
  return jsonb_build_object('status', 'applied', 'last_batch_id', p_batch_id, 'ops', v_count);
end;
$$;

-- Deletes everything of deleted profiles from all of a laptop's databases. p_digests are the hashes
-- of the profile ids (telemetry_digest). Besides the rows with the profile's id it deletes those of
-- its turns and sessions, and every event whose payload, valid JSON or not, names the profile, a
-- turn or a session of it. It counts as a request of p_source_id, so an older one that arrives later is ignored.
create function public.telemetry_purge_profiles(
  p_device_id uuid, p_source_id uuid, p_batch_id bigint, p_digests text[]
) returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_last      bigint;
  v_profiles  text[];
  v_ids       text[];
  v_events    integer;
begin
  v_last := public.telemetry_begin(p_device_id, p_source_id);
  if p_batch_id is null or p_batch_id <= v_last then
    return jsonb_build_object('status', 'stale', 'last_batch_id', v_last);
  end if;

  select coalesce(array_agg(distinct p), '{}') into v_profiles
  from (
    select profile_id as p from public.telemetry_turns where device_id = p_device_id
    union select profile_id from public.telemetry_sessions where device_id = p_device_id
    union select profile_id from public.telemetry_events where device_id = p_device_id
  ) s
  where p is not null and public.telemetry_digest(p) = any (coalesce(p_digests, '{}'));

  select coalesce(array_agg(distinct i), '{}') into v_ids
  from (
    select unnest(v_profiles) as i
    union select turn_id from public.telemetry_turns where device_id = p_device_id and profile_id = any (v_profiles)
    union select session_id from public.telemetry_turns where device_id = p_device_id and profile_id = any (v_profiles)
    union select session_id from public.telemetry_sessions where device_id = p_device_id and profile_id = any (v_profiles)
  ) s
  where i is not null;

  delete from public.telemetry_retrieval_hits where device_id = p_device_id and turn_id = any (v_ids);
  delete from public.telemetry_turn_memory_used where device_id = p_device_id and turn_id = any (v_ids);
  delete from public.telemetry_turns
    where device_id = p_device_id and (profile_id = any (v_profiles) or turn_id = any (v_ids));
  delete from public.telemetry_sessions
    where device_id = p_device_id and (profile_id = any (v_profiles) or session_id = any (v_ids));
  delete from public.telemetry_events e
    where e.device_id = p_device_id
      and (e.profile_id = any (v_profiles) or e.session_id = any (v_ids) or e.turn_id = any (v_ids)
           or exists (select 1 from unnest(v_ids) as i
                      where position(i in coalesce(e.payload, '')) > 0
                         or position(i in coalesce(e.payload_json::text, '')) > 0));
  get diagnostics v_events = row_count;

  update public.telemetry_sync_sources
  set last_batch_id = p_batch_id, last_sync_at = now()
  where device_id = p_device_id and source_id = p_source_id;
  return jsonb_build_object('status', 'applied', 'last_batch_id', p_batch_id,
                            'profiles', cardinality(v_profiles), 'events', v_events);
end;
$$;

-- Nobody but the Edge Function (service_role) reads, writes or calls any of this.
revoke all on public.telemetry_sync_sources, public.telemetry_turns, public.telemetry_sessions,
  public.telemetry_events, public.telemetry_retrieval_hits, public.telemetry_turn_memory_used,
  public.telemetry_turns_by_laptop
  from public, anon, authenticated;
grant all on public.telemetry_sync_sources, public.telemetry_turns, public.telemetry_sessions,
  public.telemetry_events, public.telemetry_retrieval_hits, public.telemetry_turn_memory_used,
  public.telemetry_turns_by_laptop
  to service_role;

revoke execute on function public.telemetry_begin(uuid, uuid) from public, anon, authenticated;
revoke execute on function public.telemetry_apply_batch(uuid, uuid, bigint, jsonb, boolean) from public, anon, authenticated;
revoke execute on function public.telemetry_purge_profiles(uuid, uuid, bigint, text[]) from public, anon, authenticated;
grant execute on function public.telemetry_begin(uuid, uuid) to service_role;
grant execute on function public.telemetry_apply_batch(uuid, uuid, bigint, jsonb, boolean) to service_role;
grant execute on function public.telemetry_purge_profiles(uuid, uuid, bigint, text[]) to service_role;
