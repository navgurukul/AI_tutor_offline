-- Limits that hold even when a laptop cheats. Before, tutor-llm checked a laptop's daily total
-- before an answer and added the answer's tokens after it, from DeepSeek's last event. So an
-- answer the laptop stopped before that event counted 0 tokens, and questions sent at the same
-- moment all passed the same check.
--
-- Now every answer reserves its tokens before it goes to DeepSeek (tutor_reserve), in one step
-- that checks the limits and adds the reservation to the daily totals, one call at a time. When
-- the answer ends, tutor_settle swaps the reservation for what it really cost, or for an
-- estimate when it ended without DeepSeek's counts. An answer whose end the gateway never hears
-- about keeps its whole reservation.
--
-- Also limits how many questions a laptop may ask per minute and how many of its answers may
-- be streaming at once.
--
-- Safe to apply before tutor-llm is deployed again: tutor_today and tutor_record_usage stay,
-- for the function now deployed. Drop them once the new one is.

alter table public.tutor_settings
  -- Questions one laptop may ask per minute. A student types far slower; a script does not.
  add column max_questions_per_minute     integer not null default 6,
  -- Answers of one laptop streaming at the same time. 2, not 1, so an answer whose end the
  -- gateway missed does not block that laptop's next question.
  add column max_open_answers_per_device  integer not null default 2,
  -- How long an answer counts as streaming. The longest takes well under a minute.
  add column open_answer_seconds          integer not null default 120;

alter table public.tutor_usage
  add column reserved_tokens  integer,      -- held against the limits before the answer
  add column charged_tokens   integer,      -- what the answer finally counted for
  add column settled_at       timestamptz;  -- when it ended; null while 'open'

-- status is now also 'open': reserved, not yet ended. An 'open' row older than
-- open_answer_seconds is an answer whose end the gateway never heard about.
comment on column public.tutor_usage.status is
  '''open'' (reserved, not ended), ''ok'', ''cancelled'' (ended without DeepSeek''s counts: charged an estimate) or ''upstream_error''';

-- Checks a laptop's limits and, if p_tokens fit, reserves them. verdict is 'ok' with the new
-- tutor_usage row's id, or why not: 'busy', 'too_fast', 'device_limit' or 'all_limit'.
create function public.tutor_reserve(
  p_device_id  uuid,
  p_model      text,
  p_tokens     integer,
  p_ip         inet default null
) returns table (verdict text, usage_id bigint)
language plpgsql
security definer
set search_path = public
as $$
declare
  s              tutor_settings%rowtype;
  v_day          date := (now() at time zone 'utc')::date;
  v_device_limit integer;
  v_device_used  bigint;
  v_all_used     bigint;
  v_id           bigint;
begin
  -- Locking the one settings row makes reservations wait for each other, so two questions
  -- never both see the room that only one of them fits in. Each takes a few milliseconds.
  select * into s from tutor_settings for update;

  select daily_token_limit into v_device_limit from tutor_devices where device_id = p_device_id;

  if (select count(*) from tutor_usage
      where device_id = p_device_id
        and status = 'open'
        and created_at > now() - make_interval(secs => s.open_answer_seconds))
     >= s.max_open_answers_per_device then
    return query select 'busy'::text, null::bigint;
    return;
  end if;

  if (select count(*) from tutor_usage
      where device_id = p_device_id and created_at > now() - interval '1 minute')
     >= s.max_questions_per_minute then
    return query select 'too_fast'::text, null::bigint;
    return;
  end if;

  select coalesce(sum(tokens), 0) into v_device_used
  from tutor_daily_usage where device_id = p_device_id and day = v_day;
  if v_device_used + p_tokens > v_device_limit then
    return query select 'device_limit'::text, null::bigint;
    return;
  end if;

  select coalesce(sum(tokens), 0) into v_all_used from tutor_daily_usage where day = v_day;
  if v_all_used + p_tokens > s.global_daily_token_limit then
    return query select 'all_limit'::text, null::bigint;
    return;
  end if;

  insert into tutor_usage (device_id, model, status, reserved_tokens, ip)
  values (p_device_id, p_model, 'open', p_tokens, p_ip)
  returning id into v_id;

  insert into tutor_daily_usage (device_id, day, tokens, questions)
  values (p_device_id, v_day, p_tokens, 1)
  on conflict (device_id, day) do update
    set tokens = tutor_daily_usage.tokens + excluded.tokens,
        questions = tutor_daily_usage.questions + 1;

  update tutor_devices
  set last_seen = now(), last_ip = coalesce(p_ip, last_ip)
  where device_id = p_device_id;

  return query select 'ok'::text, v_id;
end;
$$;

-- Ends a reserved answer: records how it ended and swaps its reservation in the daily totals
-- for p_charged_tokens. The day is the one it was reserved on, even past UTC midnight. Ending
-- an answer twice changes nothing.
create function public.tutor_settle(
  p_usage_id           bigint,
  p_status             text,
  p_charged_tokens     integer,
  p_prompt_tokens      integer,
  p_completion_tokens  integer,
  p_cache_hit_tokens   integer,
  p_first_byte_ms      integer
) returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  v_device_id  uuid;
  v_day        date;
  v_reserved   integer;
begin
  update tutor_usage
  set status = p_status,
      charged_tokens = p_charged_tokens,
      prompt_tokens = p_prompt_tokens,
      completion_tokens = p_completion_tokens,
      cache_hit_tokens = p_cache_hit_tokens,
      first_byte_ms = p_first_byte_ms,
      settled_at = now()
  where id = p_usage_id and settled_at is null
  returning device_id, (created_at at time zone 'utc')::date, reserved_tokens
  into v_device_id, v_day, v_reserved;

  if not found then
    return;
  end if;

  update tutor_daily_usage
  set tokens = greatest(tokens + p_charged_tokens - coalesce(v_reserved, 0), 0)
  where device_id = v_device_id and day = v_day;
end;
$$;

revoke execute on function public.tutor_reserve from public, anon, authenticated;
revoke execute on function public.tutor_settle from public, anon, authenticated;
