-- Laptops register themselves under their computer name and an id that is the same for every
-- Windows user of the laptop (a hash of its MachineGuid). So one laptop can now hold several
-- tokens, one per Windows user, and registering again adds a token instead of replacing the
-- one another user holds. Also keeps the public IP each laptop registers and asks from: the
-- network's (a school's router or a phone's hotspot), never the laptop's own address.
--
-- Safe to apply before the functions are deployed: the earlier tutor-enroll and tutor-llm keep
-- working, since tutor_devices.token_hash stays and tutor_record_usage's new p_ip has a default.

alter table public.tutor_devices
  add column enroll_ip  inet,             -- the public IP it first registered from
  add column last_ip    inet;             -- the public IP of its last registration or answer

-- Older rows only: the functions now read tokens from tutor_device_tokens.
alter table public.tutor_devices alter column token_hash drop not null;

alter table public.tutor_usage add column ip inet;  -- the public IP the answer was asked from

-- A laptop's tokens, one per registration. The laptop holds the token; the table its SHA-256.
create table public.tutor_device_tokens (
  token_hash  text primary key,
  device_id   uuid not null references public.tutor_devices on delete cascade,
  created_at  timestamptz not null default now()
);

create index tutor_device_tokens_device on public.tutor_device_tokens (device_id);

alter table public.tutor_device_tokens enable row level security;

-- Laptops registered before this migration keep their token.
insert into public.tutor_device_tokens (token_hash, device_id, created_at)
select token_hash, device_id, created_at from public.tutor_devices where token_hash is not null;

-- The same as before, with the IP the answer came from.
drop function public.tutor_record_usage(uuid, text, integer, integer, integer, integer, text);

create function public.tutor_record_usage(
  p_device_id          uuid,
  p_model              text,
  p_prompt_tokens      integer,
  p_completion_tokens  integer,
  p_cache_hit_tokens   integer,
  p_first_byte_ms      integer,
  p_status             text,
  p_ip                 inet default null
) returns void
language sql
security definer
set search_path = public
as $$
  insert into tutor_usage (device_id, model, prompt_tokens, completion_tokens,
                           cache_hit_tokens, first_byte_ms, status, ip)
  values (p_device_id, p_model, p_prompt_tokens, p_completion_tokens,
          p_cache_hit_tokens, p_first_byte_ms, p_status, p_ip);

  insert into tutor_daily_usage (device_id, day, tokens, questions)
  values (p_device_id, (now() at time zone 'utc')::date,
          coalesce(p_prompt_tokens, 0) + coalesce(p_completion_tokens, 0), 1)
  on conflict (device_id, day) do update
    set tokens = tutor_daily_usage.tokens + excluded.tokens,
        questions = tutor_daily_usage.questions + 1;

  update tutor_devices
  set last_seen = now(), last_ip = coalesce(p_ip, last_ip)
  where device_id = p_device_id;
$$;

revoke execute on function public.tutor_record_usage from public, anon, authenticated;

-- The same view, with where each laptop was last seen from.
create or replace view public.tutor_usage_last_30_days
with (security_invoker = true)
as
select d.label as laptop_name,
       d.install_id,
       d.enabled,
       coalesce(sum(u.tokens), 0) as tokens,
       coalesce(sum(u.questions), 0) as questions,
       d.daily_token_limit,
       d.last_seen,
       d.last_ip
from public.tutor_devices d
left join public.tutor_daily_usage u
  on u.device_id = d.device_id and u.day > (now() at time zone 'utc')::date - 30
group by d.device_id
order by tokens desc;
