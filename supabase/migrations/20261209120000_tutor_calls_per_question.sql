-- Lets a student ask three questions within a minute and get each one's full online answer.
--
-- One online question makes up to 5 calls to tutor-llm, and each counts against
-- max_questions_per_minute:
--   1. the answer
--   2. and 3. the answer key for its practice question: _KEY and _SOLVE, asked at the same time
--   4. Ask next
--   5. memory, when it is on (off in the installers for now)
-- Three questions a minute is 15 calls; 6 refused the third question's answer key. 20 leaves room
-- for a fourth question's answer.
--
-- The key's two calls, Ask next and memory start together as the answer ends, before the
-- gateway has always settled the answer: 5 open at once. 2 refused the answer key as 'busy'.
--
-- The daily token limits still bound what a laptop can spend, whatever these are. A value set by
-- hand above these in the dashboard is kept.
--
-- Apply with `supabase db push`. tutor-llm reads tutor_settings on every call, so it needs no
-- new deploy.

alter table public.tutor_settings
  alter column max_questions_per_minute    set default 20,
  alter column max_open_answers_per_device set default 5;

update public.tutor_settings
set max_questions_per_minute    = greatest(max_questions_per_minute, 20),
    max_open_answers_per_device = greatest(max_open_answers_per_device, 5)
where id;
