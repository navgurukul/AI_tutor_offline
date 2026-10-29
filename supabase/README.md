# Online gateway (Supabase)

The tutor answers with DeepSeek when the laptop is online and with Ollama when it is not
(`backend/src/ai_tutor/llm/providers/hybrid`). Laptops never hold the DeepSeek key. They call
this gateway, a Supabase project of its own (separate from Ella's), which holds the key as a
secret.

```
Setup ── computer name + laptop id ──▶ tutor-enroll ──▶ token for this laptop (stored on the laptop)
Laptop ── Bearer token ─▶ tutor-llm ─────▶ DeepSeek, streamed back unchanged
                              └─ records tokens per laptop in tutor_usage
```

| Path | What it is |
|---|---|
| `functions/tutor-enroll` | Registers a laptop (its computer name and laptop id) and returns a token of its own, one per Windows user. Keeps the public IP it registered from. Limited to `max_new_devices_per_hour` new laptops |
| `functions/tutor-llm` | OpenAI-compatible `/chat/completions`: checks the token, the laptop's daily limit and the limit for all laptops together, forces the model, caps `max_tokens`, streams DeepSeek's answer, records its token counts and the public IP it was asked from |
| `migrations/` | `tutor_settings`, `tutor_devices`, `tutor_device_tokens`, `tutor_usage`, `tutor_daily_usage`, and the `tutor_usage_last_30_days` view |

Anyone with the installer can register a laptop. The token proves a call comes from a
registered laptop; the limits keep what any laptop, or all of them, can spend.

No question or answer text is stored or logged: token counts, timings, and the public IP of the
network each laptop is on (a school's router or a phone's hotspot, so laptops in one school
share it; never the laptop's own address).

Each function is one file with no local imports, so the same file deploys with the CLI or
pastes into the dashboard. Change it here first, then deploy, so Git and Supabase match.

## First setup with the CLI

Needs the [Supabase CLI](https://supabase.com/docs/guides/cli) (`brew install
supabase/tap/supabase`) and membership of the project. Run from the repository's root.

```bash
supabase login                                      # opens the browser
supabase link --project-ref <project-ref>           # from the project's URL; asks the DB password
supabase db push                                    # creates the tables
supabase secrets set DEEPSEEK_API_KEY=sk-...        # never in Git
supabase functions deploy tutor-enroll              # config.toml turns JWT verification off
supabase functions deploy tutor-llm
```

After a change to a function, deploy that function again. After a new file in `migrations/`,
run `supabase db push` again.

## First setup in the dashboard

The same, without the CLI:

1. **Tables.** SQL Editor → New query → paste all of
   `migrations/20261026120000_tutor_gateway.sql` → Run. Then the same for each later file in
   `migrations/`, oldest first (`20261028120000_tutor_laptop_ip.sql`).
2. **DeepSeek key.** Edge Functions → Secrets → add `DEEPSEEK_API_KEY`.
3. **Functions.** Edge Functions → Deploy a new function → Via Editor. Name it `tutor-enroll`,
   replace the editor's code with all of `functions/tutor-enroll/index.ts`, deploy. The same
   for `tutor-llm` with `functions/tutor-llm/index.ts`. The names must be exactly these: they
   are the laptops' URLs.
4. **JWT verification off, for both functions.** Open each function → Details → turn off
   "Enforce JWT verification" (or "Verify JWT") → save. Laptops send their own token, not a
   Supabase JWT, so with it on every request is refused with 401.

To update a function later, open it → Code → paste the new file → deploy.

Optional secrets, with their defaults:

| Secret | Default | |
|---|---|---|
| `TUTOR_LLM_MODEL` | `deepseek-flash` | The only model laptops get |
| `TUTOR_LLM_THINKING` | `disabled` | `enabled` lets DeepSeek think before answering: slower and more tokens |
| `TUTOR_LLM_MAX_TOKENS` | `1024` | Longest answer |
| `TUTOR_LLM_MAX_PROMPT_CHARS` | `48000` | Longest question with its passages and history |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | |

## Laptops and limits

Laptops register themselves when Setup runs, without asking anything: under the computer's
name (`label`), and an `install_id` that is a hash of Windows' MachineGuid. That id is the same
for every Windows user of the laptop and survives reinstalling the AI Tutor, so a laptop stays one
row with one usage history; each Windows user gets a token of their own in `tutor_device_tokens`.
The limits are in the Table Editor, and take effect on the next question; no redeploy:

| Where | Column | Default | |
|---|---|---|---|
| `tutor_settings` | `global_daily_token_limit` | 5,000,000 | All laptops together, per UTC day |
| `tutor_settings` | `max_new_devices_per_hour` | 30 | New registrations per hour |
| `tutor_settings` | `default_daily_token_limit` | 200,000 | A new laptop's daily limit |
| `tutor_devices` | `daily_token_limit` | from the above | One laptop's daily limit |

Past a limit the laptop answers with Ollama until the next UTC day. Turning a laptop off stops
its token at once:

```sql
update tutor_devices set enabled = false where label = 'DESKTOP-4F2K9';
update tutor_devices set daily_token_limit = 400000 where label = 'Lab PC 3';
update tutor_settings set global_daily_token_limit = 10000000;
```

## Usage

```sql
select * from tutor_usage_last_30_days;                -- per laptop

select d.label as laptop, u.day, u.tokens, u.questions  -- per laptop per day
from tutor_daily_usage u join tutor_devices d using (device_id)
order by u.day desc, u.tokens desc;

select day, sum(tokens), sum(questions)                 -- all laptops per day
from tutor_daily_usage group by day order by day desc;

select d.label, d.enroll_ip, d.last_ip, d.last_seen      -- where each laptop is
from tutor_devices d order by d.last_seen desc nulls last;

select u.ip, count(distinct u.device_id) as laptops, count(*) as answers  -- per network
from tutor_usage u where u.created_at > now() - interval '7 days'
group by u.ip order by answers desc;
```

Only online answers reach this table. Answers from Ollama stay on the laptop, in its own
`turns` table.

## Trying it

```bash
curl -s https://<project-ref>.supabase.co/functions/v1/tutor-enroll \
  -d '{"install_id":"dev-laptop-0001","label":"Dev laptop"}'

curl -N https://<project-ref>.supabase.co/functions/v1/tutor-llm/chat/completions \
  -H "Authorization: Bearer tut_..." \
  -d '{"messages":[{"role":"user","content":"What is photosynthesis?"}],"stream":true}'
```

The tutor then needs, in `backend/profiles/*.toml`:

```toml
[chat_model.primary]
provider    = "openai_compat"
base_url    = "https://<project-ref>.supabase.co/functions/v1/tutor-llm"
model       = "deepseek-flash"
api_key_env = "AITUTOR_LLM_API_KEY"   # the laptop's token from tutor-enroll
```
