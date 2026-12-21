# Online gateway (Supabase)

The tutor answers with DeepSeek when the laptop is online and with Ollama when it is not
(`backend/src/ai_tutor/llm/providers/hybrid`). Laptops never hold the DeepSeek key. They call
this gateway, a Supabase project of its own (separate from Ella's), which holds the key as a
secret.

```
Setup ── computer name + laptop id ──▶ tutor-enroll ──▶ token for this laptop (stored on the laptop)
Laptop ── Bearer token ─▶ tutor-llm ─────▶ DeepSeek, streamed back unchanged
                              ├─ before: reserves the most the answer can cost (tutor_reserve)
                              └─ after: swaps it for what it cost (tutor_settle)
```

| Path | What it is |
|---|---|
| `functions/tutor-enroll` | Registers a laptop (its computer name and laptop id) and returns a token of its own, one per Windows user. Keeps the public IP it registered from. Limited to `max_new_devices_per_hour` new laptops. A GET with the token says whether it still works (200, 401 unknown, 403 turned off): the launcher checks once a day and registers again on a 401, and every laptop registers again when `llm_gateway` changes |
| `functions/tutor-llm` | OpenAI-compatible `/chat/completions`: checks the token, reserves the question's tokens plus `max_tokens` against the laptop's daily limit and the limit for all laptops together (also limiting questions per minute and answers at once), forces the model, caps `max_tokens`, streams DeepSeek's answer, then records what it cost and the public IP it was asked from |
| `functions/tutor-prompt` | GET with the token: the live version of the online (DeepSeek) prompt for the laptop's template set, contract and channel (`tutor_prompt_active`; no channel is prod), or the release's own `min_version` while it is newer; 304 when the laptop already has it, `{"version": null}` when none is live |
| `migrations/` | `tutor_settings`, `tutor_devices`, `tutor_device_tokens`, `tutor_usage`, `tutor_daily_usage`, `tutor_guardrail_daily`, `tutor_prompt_versions`, `tutor_prompt_active`, and the `tutor_usage_last_30_days` view |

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
supabase functions deploy tutor-prompt
```

After a change to a function, deploy that function again. After a new file in `migrations/`,
run `supabase db push` again.

For the prompt channels (#79), keep this order: `supabase db push`, then `supabase functions
deploy tutor-prompt`, and only then publish to dev. Once a dev version is live, the old
`tutor-prompt` finds two live rows and answers 503; the new function before `db push` answers 503
too. Laptops keep their saved prompt meanwhile, so students see no change, but every check fails
until both are in.

## First setup in the dashboard

The same, without the CLI:

1. **Tables.** SQL Editor → New query → paste all of
   `migrations/20261026120000_tutor_gateway.sql` → Run. Then the same for each later file in
   `migrations/`, oldest first (`20261028120000_tutor_laptop_ip.sql`, then
   `20261116120000_tutor_reserve_tokens.sql`, then `20261123120000_tutor_guardrails.sql`, then
   `20261208120000_tutor_prompts.sql`, then `20261209120000_tutor_calls_per_question.sql`).
2. **DeepSeek key.** Edge Functions → Secrets → add `DEEPSEEK_API_KEY`.
3. **Functions.** Edge Functions → Deploy a new function → Via Editor. Name it `tutor-enroll`,
   replace the editor's code with all of `functions/tutor-enroll/index.ts`, deploy. The same
   for `tutor-llm` with `functions/tutor-llm/index.ts`, and for `tutor-prompt` with
   `functions/tutor-prompt/index.ts`. The names must be exactly these: they are the laptops' URLs.
4. **JWT verification off, for all three functions.** Open each function → Details → turn off
   "Enforce JWT verification" (or "Verify JWT") → save. Laptops send their own token, not a
   Supabase JWT, so with it on every request is refused with 401.

To update a function later, open it → Code → paste the new file → deploy.

Optional secrets, with their defaults:

| Secret | Default | |
|---|---|---|
| `TUTOR_LLM_MODEL` | `deepseek-flash` | The only model laptops get |
| `TUTOR_LLM_THINKING` | `disabled` | `enabled` lets DeepSeek think before answering: slower and more tokens |
| `TUTOR_LLM_MAX_TOKENS` | `1600` | Longest answer; the same as the laptop's own limit, so online answers are not cut shorter than offline ones |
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
| `tutor_settings` | `max_questions_per_minute` | 20 | Calls one laptop may make per minute. A question makes up to 5 (answer, two for its answer key, Ask next, memory), so 3 questions a minute fit |
| `tutor_settings` | `max_open_answers_per_device` | 5 | Calls of one laptop streaming at once: a question's extras start together as its answer ends |
| `tutor_settings` | `open_answer_seconds` | 120 | How long an answer whose end was never heard counts as streaming |
| `tutor_devices` | `daily_token_limit` | from the above | One laptop's daily limit |

Every answer reserves the most it can cost (its question, at about 3 characters a token, plus
`max_tokens`) before DeepSeek is asked, so questions sent at the same moment cannot all slip
under a limit. When it ends, the reservation becomes what DeepSeek counted. An answer the
laptop stopped before DeepSeek's counts arrived is charged an estimate (the question plus the
text sent so far), not 0, and one whose end the gateway never heard about keeps its whole
reservation. A laptop near its limit is refused a long question it might not fit.

Past a limit the laptop answers with Ollama until the next UTC day. Turning a laptop off stops
its tokens at once, and it gets no new one by registering again:

```sql
update tutor_devices set enabled = false where label = 'DESKTOP-4F2K9';
update tutor_devices set daily_token_limit = 400000 where label = 'Lab PC 3';
update tutor_settings set global_daily_token_limit = 10000000;
```

## Guardrails

`tutor-llm` applies the gateway's guardrails (`docs/architecture/Guardrails for Online
Answers.md`, 4.3) from columns of `tutor_settings`. It reads them at most once a minute, so a
change in the dashboard (Table Editor → `tutor_settings`) reaches every laptop within a minute.

| Column | What it does |
|---|---|
| `online_enabled` | **The kill switch.** `false`: every laptop answers with Ollama (503, ask again in 10 minutes). Use it first in an incident, while the cause is found |
| `safety_preamble`, `safety_preamble_version` | Put first in every request, before the laptop's own prompt, which a laptop can't remove. Raise the version with every change |
| `safety_check_level` | DeepSeek's own review of each question and answer: `off` (the default), `low` or `high`. Measure its cost (billed as output tokens) and its effect on the first word's time before turning it on |
| `min_app_version` | Laptops older than this answer with Ollama (426) until they are updated. Empty: all versions |

Also, without any setting: a request with tools or an unknown role is refused (400), and a
question DeepSeek refuses ("Content Exists Risk") goes back as 422 `content_refused`, which the
laptop treats as final: it shows a safe reply and never asks Ollama instead.

Each refusal is counted, with no text, per UTC day, app version and preamble version:

```sql
select day, event, app_version, preamble_version, count
from tutor_guardrail_daily
where day > current_date - 14
order by day desc, event;
```

`output_refused` counts answers DeepSeek stopped part-way (`finish_reason` of `content_filter`).
DeepSeek has default checks of its own, so it can happen with `safety_check_level` off, and more
often with it on.

## Online prompt

The fixed text of the online (DeepSeek) prompt lives in `tutor_prompt_versions`, so its wording
can change without a new installer. Laptops fetch the live version from `tutor-prompt` when the
backend starts and every 6 hours (15 minutes after a failure), in the background, so no question
waits for it (`backend/src/ai_tutor/tutor/remote_prompts.py`).

**What is stored:** every file of the online template set
(`backend/src/ai_tutor/tutor/templates/deepseek-v2/`). That is the order of the parts
(`modules.txt`), the parts (`core`, `guardrails`, `teaching`, `app_block`, `class`), the six reply
types (`interactions/*.txt`) and the per-question layout (`context.txt`). What fills it for each
question (class, excerpts, conversation, the student's profile) stays on the laptop. The offline
(Ollama) prompt is stored the same way, as its own template set (see "Offline prompt" below).
`safety_preamble` in
`tutor_settings` stays as it is, put first by `tutor-llm` whatever the laptop sends.

**Which prompt an online answer uses:** the fetched version once it passes every check, else the
last one that did (kept in the laptop's data folder as `prompts/deepseek-v2.json`), else the set
bundled in the app, as before. A laptop refuses a version, and keeps what it has, when:
- its `sha256` does not match its text, for example after the row was edited by hand;
- it is for another contract or template set;
- it names a `{field}` the app does not fill, or has a brace that breaks a prompt;
- it lacks a reply type, or a marker the app reads from replies (`<<<APP`, `<<<SUPPORT>>>`).
`template_set` in the laptop's turn log shows the version used, such as `deepseek-v2@v3`.

**Channels: dev and prod** (#79, `migrations/20261214120000_tutor_prompt_channels.sql`). Every
version belongs to a channel, and each channel has its own live version:
- `dev`: stored by a developer with `--channel dev` to try a change. A developer's checkout asks
  for dev.
- `prod`: stored when a release is tagged. Installed apps ask for prod, and so does any laptop that sends no
  channel (every one installed before channels). Version 1 became prod's live version, so they
  saw no change.

Versions share one numbering across both channels, so a number always names one row. A version
only goes live on its own channel (a trigger refuses a dev version for prod). A release installer
can also ask for `min_version`, the prod version it was built with: until a newer prod version is
live it gets that one, so a prompt reaches students with its release while older laptops keep the
live one.

**Contract.** `PROMPT_CONTRACT` in `remote_prompts.py` (now 1) is what the app can fill and read.
A wording change keeps the contract and reaches every laptop. A change that needs new app code
(a new field, reply type or marker) is published under the next contract, which only laptops
with that app get. Older laptops keep the newest version of their own contract.

### Changing the prompt: try it on dev first

A pull request that changes `backend/src/ai_tutor/tutor/templates/` gets a comment saying so
(`.github/workflows/prompt-changed.yml`). Laptops online through the gateway use the stored
version, not the folder, so before merging:

1. **Status.** With the service role key in your shell (below), from your branch:
   ```bash
   cd backend
   uv run python -m ai_tutor.tools.publish_prompt status
   ```
   It starts with `PUBLISH NEEDED: templates/deepseek-v2 differs from live dev v2` (exit 3), or
   `UP TO DATE` (exit 0). `check` gives the same answer with only a laptop's gateway token.
2. **Store it on dev and make it live there:**
   ```bash
   uv run python -m ai_tutor.tools.publish_prompt publish deepseek-v2 --notes "what changed" --activate
   ```
3. **Try it from your checkout through the gateway.** `dev.toml` asks for the dev version
   (`[prompts.online] channel = "dev"`), but only through the gateway: with a DeepSeek key it uses
   the folder as it is. For one run:
   ```bash
   export AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL=https://<project-ref>.supabase.co/functions/v1/tutor-llm
   export AITUTOR_LLM_API_KEY=tut_...   # a laptop's token: curl -s $SUPABASE_URL/functions/v1/tutor-enroll -d '{"install_id":"dev-<name>","label":"Dev laptop"}'
   ```
   Start the backend and ask a few questions online: `template_set` in the turn log shows the
   new version, such as `deepseek-v2@v3`.

One dev channel is shared by everyone: say on the team channel before making a version live on
dev while someone else is trying theirs. Prod is not written by hand: GitHub Actions stores it
when a release is tagged (below), and `publish_prompt` refuses prod elsewhere unless given
`--allow-prod`, kept for an urgent roll back.

### A release brings its own prompt

1. Merge dev into main. Every prompt change in it was published to dev and tried (above).
2. On main: `git tag installer-0.4.0 && git push origin installer-0.4.0`.
3. The Installers workflow sees a release tag (`installer-<major>.<minor>.<patch>`, nothing after
   it, on a commit on main) and runs `prompt-prod` (which waits for a reviewer where the
   `prompt-prod` environment exists, below).
   It sends the hash of the commit's `templates/deepseek-v2/` to `tutor-prompt-publish`, which
   copies the dev version holding that text to a new prod version, **not live**, and the run
   summary says which: `stored as prod v9 from dev v7`. Run again, it stores nothing new. Only
   prod's newest version is reused: a release that goes back to an older wording gets it copied
   again as the next number, so its installers never get the newer wording it replaced.
4. The installers are built only after that, with `"prompt_min_version": 9` in their
   `launcher.json`. If `prompt-prod` fails or is not approved, no installer is built.
5. Push the installers through RMS.

An updated laptop asks the gateway for at least v9 (`min_version`), so it gets the release's
prompt straight away, and never uses an older one: offline, before its first fetch, it uses the
prompt bundled in the release, which is v9's text. Laptops not yet updated stay on the live
version. Activating a prod version still reaches every laptop, but a release's laptops get the
newer of it and their own v9, so a roll back below v9 needs a new release. A test build has no
`prompt_min_version` and gets the live version.

The job fails, and stores nothing, when that text was never published to dev, or the secret or
the gateway variable is missing: publish it from
the tagged commit, try it, and re-run the job. A dev version counts live or not, so someone trying
another change on dev at release time neither blocks the release nor gets into it. Test tags
(`installer-0.4.0-test1`) and tags off main build installers without touching the prompt.

`tutor-prompt-publish` takes no prompt text and makes nothing live: with its secret, the most
anyone can do is copy a stored dev version to prod. The service role key never leaves Supabase.

One-time setup (an admin of the repository and of the Supabase project):

From the repository root (if the CLI stops at "failed to parse environment file: .env", move the
app's `.env` aside while it runs):

```bash
openssl rand -hex 32                                   # the secret: copy it
supabase secrets set PROMPT_PUBLISH_SECRET=<the secret> --project-ref <project-ref>
supabase functions deploy tutor-prompt-publish --project-ref <project-ref>
```

On GitHub, Settings > Secrets and variables > Actions > **Secrets** > New repository secret
`PROMPT_PUBLISH_SECRET`: the same secret. It must be a secret: a repository *variable* of that
name is not read, and the job fails.

Where the GitHub plan offers environments (a private repository needs Team or Enterprise), a
stricter setup is Settings > Environments > New environment `prompt-prod`, with deployment tags
`installer-*`, required reviewers (the people who release) and the environment secret
`PROMPT_PUBLISH_SECRET` in place of the repository one. Without it, `prompt-prod` runs with no
approval step; the release rule, the dev-first check and a function that cannot make anything
live still hold.

The project comes from the repository variable `AITUTOR_LLM_GATEWAY` the installers already use
(`https://<project-ref>.supabase.co/functions/v1`; a `.../tutor-llm` URL works too).
A tag ruleset limiting who can create `installer-*` tags keeps releases to the same people.

### Publishing a version

Version 1 is the text bundled in the app (`templates/deepseek-v2/`). Change the text in Git first,
so the repository and this table hold the same words, run the evals, then publish it with the
service role key (Dashboard > Project Settings > API keys), kept in your shell only:

```bash
export SUPABASE_URL=https://<project-ref>.supabase.co
export SUPABASE_SERVICE_ROLE_KEY=...
cd backend

uv run python -m ai_tutor.tools.publish_prompt status       # versions, channels, and what is live
uv run python -m ai_tutor.tools.publish_prompt publish deepseek-v2 --channel dev --notes "Shorter teaching rules"
uv run python -m ai_tutor.tools.publish_prompt activate deepseek-v2 2      # live on its own channel
```

`publish` adds the folder's text as the next version number on the channel given (`--channel`,
dev when left out; prod needs `--allow-prod`), and adds nothing when that channel's newest
version already holds the same text. Going back to an older wording adds it again as the next
number, so a release built with it never gets the newer wording it replaced. `publish ...
--activate` adds it and makes it live in one step. `--dry-run` before any command shows what it
would do. Publish on the test project first.

Without the key, `ai_tutor.tools.prompt_to_sql` prints the same as SQL to paste into the SQL editor:

```bash
uv run python -m ai_tutor.tools.prompt_to_sql deepseek-v2 --version 2 --channel dev --activate \
    --notes "Shorter teaching rules" > /tmp/prompt-v2.sql
```

It is safe to run twice. Using a version number that already holds other text stops with an
error.

A version is never edited (a trigger refuses it; only `notes` may change). To change the
wording, add the next version.

### Switching versions and going back

`publish_prompt activate deepseek-v2 1` goes back to version 1 on its channel, and
`publish_prompt off deepseek-v2 --channel prod` sends laptops on prod back to the prompt bundled in
their app. The same in SQL:

```sql
-- Which version is live, and what exists
select * from tutor_prompt_active;
select template_set, version, contract, channel, sha256, notes, created_at
  from tutor_prompt_versions order by template_set, version;

-- Make another stored prod version live, such as going back to 1
update tutor_prompt_active set version = 1
  where template_set = 'deepseek-v2' and contract = 1 and channel = 'prod';

-- Back to the prompt bundled in each laptop's app, for prod
delete from tutor_prompt_active
  where template_set = 'deepseek-v2' and contract = 1 and channel = 'prod';
```

Neither reaches a laptop whose release asked for a newer `min_version`: it keeps its release's
version until a newer prod version is live. A rollback reaches only laptops with no
`min_version`, or one older than the version made live.

`tutor-prompt` caches for a minute, and laptops check at every start and every 6 hours. For an
urgent change, `online_enabled = false` in `tutor_settings` stops all online answers at once.

## Offline prompt

The offline (Ollama) prompt, `poc-v1`, is in the same tables as its own template set: no other
table and no migration. A laptop fetches it whenever it has internet, with the same checks,
channels, contract and release pin as the online prompt, keeps it in its data folder
(`prompts/poc-v1.json`, or `poc-v1.dev.json` on dev) and answers offline with it from then on. A
question never waits for the fetch. Without a kept copy it uses the set bundled in its app.

- **What is stored:** `templates/poc-v1/system.txt` as the one part `system` (`modules` is
  `{system}`), `context.txt` as `context`, and no `interactions`. The laptop rebuilds it as the
  single-file set it bundles, so the same text gives exactly the same prompt.
- **Who fetches it:** a laptop with the gateway and its token (enrolled), whichever model answers.
  A laptop that never enrolled, or a checkout with its own DeepSeek key, uses its bundled copy.
- **Its log:** `prompts.version` "Offline prompt: poc-v1@v2" at the fetch, and `template_set`
  `poc-v1@v2` in each offline turn of `turn.completed` and `turns-backend.csv`.
- **Its own release version:** `offline_prompt_min_version` in `launcher.json`, given to the
  backend as `AITUTOR__PROMPTS__MIN_VERSION`. The online one stays `prompt_min_version`
  (`AITUTOR__PROMPTS__ONLINE__MIN_VERSION`); neither is ever taken for the other.
- **Apps before this:** 1.0.0 and older never ask for it and keep their bundled offline prompt,
  so storing or changing `poc-v1` here changes nothing for them.

Every command of the online prompt works with `poc-v1` in place of `deepseek-v2`. The first time,
store the bundled text on dev (the seed) and make it live there:

```bash
cd backend
uv run python -m ai_tutor.tools.publish_prompt publish poc-v1 --notes "Offline prompt as bundled" --activate --dry-run
uv run python -m ai_tutor.tools.publish_prompt publish poc-v1 --notes "Offline prompt as bundled" --activate
# Without the key, the same as SQL for the SQL editor:
uv run python -m ai_tutor.tools.prompt_to_sql poc-v1 --version 1 --channel dev --activate \
    --notes "Offline prompt as bundled" > /tmp/poc-v1-v1.sql
```

**Before the next release tag:** the release job stores `poc-v1` as prod too, copied from the dev
version with the same text, and builds no installer when there is none. So publish `poc-v1` to
dev (above) in the project the installers use before tagging, as for `deepseek-v2`.

Change the offline wording only after the Ollama evals (`content/eval/`), quality and latency:
every extra line costs the 2B model time on every turn, on every laptop that fetches it.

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
