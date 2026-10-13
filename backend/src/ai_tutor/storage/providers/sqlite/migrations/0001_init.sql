-- state schema v1: students, their chats, and each chat's questions and answers (06 §3).
-- Times are ISO 8601 UTC text, which sorts in time order.

create table meta (
  key   text primary key,             -- 'schema_version'
  value text not null
);

create table profiles (               -- a student using the laptop
  id         text    primary key,     -- 32 hex
  name       text    not null unique collate nocase,  -- a pseudonym, such as 'Bright Dolphin'
  avatar     text    not null,        -- an avatar key, such as 'dolphin'
  grade      integer not null,
  created_at text    not null,
  updated_at text    not null
);

create table sessions (               -- one chat in the sidebar
  id           text    primary key,   -- 32 hex
  profile_id   text    not null references profiles(id) on delete cascade,
  grade        integer not null,      -- the class and subject the chat was asked in
  subject      text    not null,
  language     text    not null default 'en-IN',
  display_name text,
  created_at   text    not null,
  updated_at   text    not null       -- bumped on every question; the history sorts by it
);
create index idx_sessions_profile on sessions(profile_id, updated_at desc);

create table turns (                  -- one question and its answer inside a chat
  id           text    primary key,   -- 32 hex
  session_id   text    not null references sessions(id) on delete cascade,
  seq          integer not null,      -- 1, 2, 3 … within the chat
  question     text    not null,
  input_mode   text    not null check (input_mode in ('voice', 'text')),
  model        text    not null,      -- the chat model that answered
  answer       text,                  -- null until the answer has words
  status       text    not null
               check (status in ('streaming', 'completed', 'cancelled', 'failed')),
  sources_json text    not null default '[]',  -- the passages the answer was given
  created_at   text    not null,
  completed_at text,
  unique (session_id, seq)
);

-- The one student until profiles can be created. The UI opens it by this id.
insert into profiles (id, name, avatar, grade, created_at, updated_at)
values ('e4b7c2a19f3d4e6b8a0c5d7f9e1b3a26', 'Bright Dolphin', 'dolphin', 9,
        '2026-10-12T00:00:00+00:00', '2026-10-12T00:00:00+00:00');
