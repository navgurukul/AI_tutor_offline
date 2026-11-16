# Online LLM for the AI Tutor: Cloudflare Workers or our Supabase

*Status: decided, 16 Nov 2026: **Supabase**, in a project of its own. This replaces the
recommendation in sections 1 and 6, which chose Cloudflare. The decision record is ADR-0013 in
`AI Tutor Architecture.md`; sections 2–5 are kept as the comparison it was made from.*

## 0. Decision (16 Nov 2026)

The gateway is built on **Supabase Edge Functions** (`supabase/`), in a Supabase project of its own,
not Ella's. Why it changed from Cloudflare, and what that choice still needs:

| Supabase's drawback (section 5) | Where it stands |
|---|---|
| Free projects pause after a week of low activity | **Open.** The gateway project must be on Pro before release (D-11 in the architecture doc). A paused gateway does not break the tutor: every laptop answers with Ollama until it is restored |
| Blast radius: tutor traffic shares quotas with other apps | Gone: the gateway has a project of its own |
| Rate limits and analytics must be built | Built (`supabase/migrations`): each answer reserves its tokens against the laptop's and all laptops' daily limits in one atomic call before DeepSeek is asked; stopped answers are charged an estimate; 6 questions a minute and 2 answers at once per laptop; new laptops per hour capped. Usage is plain SQL (`supabase/README.md`) |

What decided it: a database. Reserving tokens atomically, and usage per laptop and per day, are a
few lines of SQL in Postgres; on Cloudflare they need D1 or KV and more code.

How the build differs from this document's plan:

- **No per-school or per-project tokens (requirement 2).** There are no schools or accounts:
  anyone with the installer registers a laptop, and the token says only that it registered.
  Cost is bounded by the limits above instead. Per-organisation codes wait until there are
  organisations to give them to.
- **Requirement 7 is not met yet.** The gateway stores no question or answer text, but it keeps
  each laptop's computer name and the public IP of every answer. Section 8's question 1 is still
  open, and is now a release blocker (D-10). The installer tells the person installing where
  questions go.
- **The first-word timeout is 6 s, not 4 s** (28 Oct 2026 eval: 4 s let 1 in 20 answers fall back).
  A failure keeps the online model off for as long as it says (until UTC midnight for a used-up
  daily limit, an hour for a refused token, not at all for a question too long), else 60 s.

## 1. Summary

The AI Tutor will answer with **DeepSeek when the laptop is online** and fall back to the **local
Ollama model when it is not**, with no action needed from the student.

The DeepSeek API key cannot be shipped inside the Windows installer: anyone with a copy of the
installer could read it and spend our balance. Every installed laptop will instead call a small
**gateway** that NavGurukul hosts. The gateway holds the key and forwards requests to DeepSeek.

We compared two places to host that gateway:

| | Cloudflare Workers (+ AI Gateway) | Supabase Edge Functions (our existing Supabase) |
|---|---|---|
| **Fit for a key-hiding proxy** | Built for this | Works well |
| **Cost to start** | $0 (Free plan) | $0 extra if our project is on Pro; Free plan has a pausing risk |
| **Main risk** | A new platform for the team | Free projects pause after a week of inactivity |
| **Best when** | We want a light, shared AI gateway for many projects | We want usage records and school accounts in a database we already run |

**Recommendation (October 2026): Cloudflare Workers with Cloudflare AI Gateway.** The one
exception: choose **Supabase** if our existing project is on a paid plan *and* we want per-school
usage reports in its database from day one. Section 6 explains the reasoning. *Replaced by
section 0: the gateway is on Supabase.*

The app is built so this choice can change later. The tutor only knows a gateway URL and a token,
so moving between the two is a configuration change, not a rebuild.

## 2. What we are building

```
 Student laptop (Windows .exe)                     NavGurukul cloud              DeepSeek
 ┌───────────────────────────────┐   online   ┌──────────────────────┐      ┌─────────────┐
 │ Tutor backend                 │ ─────────▶ │ Gateway              │ ───▶ │ DeepSeek API│
 │  "hybrid" chat model          │  token     │  holds the API key   │      └─────────────┘
 │   1. try the gateway (≈4 s)   │            │  checks the token    │
 │   2. else local Ollama        │            │  rate-limits, logs   │
 │      qwen3.5:2b (on laptop)   │            └──────────────────────┘
 └───────────────────────────────┘
          offline: Ollama only, as today
```

- **Online:** the question, with its textbook passages, goes to DeepSeek through the gateway.
  The answer streams back word by word.
- **Offline, or the gateway is down:** the same question goes to Ollama on the laptop, which is
  how every answer is produced today.
- **Speech recognition and text-to-speech do not change.** They stay on the laptop.

## 3. Requirements for the gateway

1. **Keep the DeepSeek key secret.** It is stored only on the gateway, never on a laptop or in Git.
2. **Accept only our apps.** Each project, and ideally each school or install, has its own token
   that can be revoked without affecting others.
3. **Limit abuse and cost.** Rate limits per token, plus a spend alert on the DeepSeek account.
4. **Stream answers.** A tutor answer is about 400 tokens and must start appearing within a second
   or two.
5. **Stay available with little traffic** (school holidays, small pilots).
6. **Serve other NavGurukul projects later** without a redesign.
7. **Handle student data with care.** Log counts and timings, not the questions themselves
   (see section 8).

## 4. Option A: Cloudflare Workers + AI Gateway

A Worker is a small function that runs on Cloudflare's network, including many locations in India.
AI Gateway is a free Cloudflare layer in front of AI providers that adds analytics, caching and
rate limiting. It supports DeepSeek as a provider (marked beta).

**Plan facts (checked October 2026):**

| | Workers Free | Workers Paid |
|---|---|---|
| Price | $0 | $5/month minimum |
| Requests | 100,000 per day | 10 million/month included, then $0.30 per million |
| CPU time per request | 10 ms | 30 s by default, up to 5 min |
| Duration | No limit while the client stays connected | Same |

Waiting on DeepSeek does not count as CPU time, so a proxy that streams a 20-second answer uses
only a few milliseconds of CPU. AI Gateway's analytics, caching and rate limiting are free.

**Pros**
- Fits the job exactly: no database or server to manage.
- Always on: no pausing when traffic is low.
- Usage analytics, rate limiting and logs come from AI Gateway with almost no code.
- The free plan covers a large rollout. For example, 50 schools × 30 students × 20 questions a day
  is 30,000 requests, under the 100,000 daily limit.
- Easy to reuse: other projects get their own token, or their own gateway, on the same account.

**Cons**
- A new platform and account for the team to learn and own.
- No built-in database. Per-school records would need Cloudflare KV or D1, or a later link to
  Supabase.
- AI Gateway's DeepSeek support is labelled beta.
- The 10 ms CPU limit on the Free plan leaves little room for heavy logic in the Worker. Token
  checks and forwarding fit easily.

## 5. Option B: Supabase Edge Functions (our existing Supabase)

An Edge Function in our existing Supabase project would hold the key as a secret and forward
requests to DeepSeek.

**Plan facts (checked October 2026):**

| | Free | Pro |
|---|---|---|
| Price | $0 (2 active projects) | From $25/month |
| Edge Function invocations | 500,000 per month | 2 million/month, then $2 per million |
| Longest run of one request | 150 s | 400 s |
| CPU time per request | 2 s (waiting on DeepSeek not counted) | Same |
| Inactivity pausing | **Paused after a week of low activity** | Never paused |

**Pros**
- The team may already know it, and it has one dashboard alongside our other data.
- A database is right there: tokens per school, usage per day and cost reports are simple tables.
- Supabase Auth is available if teachers or students ever need accounts.
- No extra cost if our project is already on Pro.

**Cons**
- **On the Free plan the project pauses after a week of low activity**, and a paused project's
  functions stop answering. The tutor would then fall back to Ollama, so nothing breaks, but
  students lose the better model until someone restores the project. This alone rules out the
  Free plan for production.
- **Blast radius:** tutor traffic would share quotas and limits with whatever else the existing
  project runs. A spike or abuse of the gateway could affect those apps, and the reverse.
- Rate limiting and analytics have to be built ourselves (tables plus code). Cloudflare gives
  these for free.
- 500,000 invocations a month on Free is about 16,000 a day, a sixth of Cloudflare's free allowance.

## 6. Decision

### How to choose

| If… | Choose |
|---|---|
| We want the simplest, always-on, low-cost gateway that other projects can reuse | **Cloudflare** |
| Our Supabase project is on the **Free** plan | **Cloudflare**, because of pausing |
| Our Supabase project is on **Pro**, and we want per-school usage and billing tables now | **Supabase**, in a separate project or with clear quotas |
| We need user logins (teachers or students) soon | **Supabase** |

### Our choice in October 2026: Cloudflare Workers + AI Gateway

*Replaced on 16 Nov 2026 by section 0: Supabase.*

1. **The job is narrow.** We forward requests and hide a key. We don't need a database for that,
   and Cloudflare gives analytics and rate limits without building them.
2. **It stays on.** School usage is seasonal, and a gateway that pauses during holidays is a risk
   we avoid entirely.
3. **It is isolated.** Tutor traffic cannot affect our existing Supabase apps, and the reverse.
4. **It is cheaper at scale.** It has six times the free request allowance, and the paid plan is
   $5 a month instead of $25.
5. **The choice is reversible.** If we later need usage tables or accounts, the Worker can write to
   Supabase, or we can move the gateway there. Laptops only need a new URL and token.

## 7. Implementation plan

### Phase 1: Gateway (about 2–3 days)
1. Create a private repository, `navgurukul-ai-gateway`, and a Cloudflare account owned by
   NavGurukul (not a personal one).
2. Create an AI Gateway with DeepSeek as the provider. Store the DeepSeek key as a Worker secret.
3. Write the Worker:
   - Exposes an OpenAI-compatible `POST /v1/chat/completions` endpoint.
   - Checks a bearer token against an allow-list of projects and installs, held as secrets or in
     KV, so a token can be revoked.
   - Rate-limits each token, for example 30 requests per minute.
   - Forwards to DeepSeek through AI Gateway and streams the answer back unchanged.
   - Never logs question or answer text, only token id, model, token counts and latency.
4. Set a low prepaid balance on a **DeepSeek account used only by this gateway**, with a spend
   alert. Do not reuse a personal or main key.
5. Test streaming, a revoked token, rate limiting, and DeepSeek being unreachable.

### Phase 2: Tutor backend (done, branch `feature/hybrid-llm`)
1. `llm/providers/openai_compat` streams chat from any OpenAI-compatible URL. DeepSeek's
   current model name is `deepseek-flash`.
2. `llm/providers/hybrid` wraps the gateway (primary) and Ollama (fallback):
   - It tries the gateway with a short timeout to the first word (`first_token_timeout_s`, 4 s).
   - On a connection error, timeout, server error, refused token or exhausted balance before any
     word arrives, Ollama answers the same question.
   - After a failure, the gateway is skipped for `cooldown_s` (60 s), so an offline laptop doesn't
     wait on every question.
   - With no token set, the gateway is skipped without trying.
   - If the gateway drops mid-answer, that answer ends with an error. The words already shown
     can't be taken back, so the next question goes to Ollama.
3. Keep Ollama loaded (`keep_alive = -1`, already the case in the shipped profile) so the first
   offline answer is instant.
4. Record which model produced each answer in the turn log and the Dev panel.
5. Profile:
   ```toml
   [chat_model]
   provider = "hybrid"

   [chat_model.primary]
   provider = "openai_compat"
   base_url = "https://<gateway>/v1"
   model    = "deepseek-flash"

   [chat_model.fallback]   # today's Ollama settings
   provider = "ollama"
   model    = "qwen3.5:2b-q4_K_M"
   ```
   The token comes from the environment variable `api_key_env` names (`AITUTOR_LLM_API_KEY`),
   never from Git. `dev.toml` points at DeepSeek directly, so a developer can try it with their
   own key until the gateway exists.
6. Tests with fake providers cover online, offline, slow first word, cooldown, no token,
   mid-answer drop and refused token.

Students' laptops: `reference-8gb.toml` is `hybrid`, with an empty `base_url`. The gateway is
built on Supabase Edge Functions (`supabase/`, in a project separate from Ella's). No token is
built into the installer. Setup writes only the gateway's public URL into
`config\launcher.json` (`/DLlmGateway`, from the `AITUTOR_LLM_GATEWAY` variable in CI) and asks
nothing. `aitutor_launcher.py --enroll` registers the laptop at `tutor-enroll` under its
computer name and a hash of Windows' MachineGuid, the same for every Windows user of it, and
keeps its own token in `%LOCALAPPDATA%\AITutor\config\online.json`; without
internet during Setup, the launcher retries on later starts. Anyone with the installer can
register, so spending is bounded by limits instead: new laptops per hour, tokens per laptop per
day, and tokens for all laptops per day (`tutor_settings`). The launcher passes the
`tutor-llm` URL and the token on as `AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL` and
`AITUTOR_LLM_API_KEY`. Without them every answer comes from Ollama. The launcher's install check
reads `chat_model.fallback.model`.

### Phase 3: Installer and pilot (about 2 days)
1. Setup registers each laptop silently, under its computer name and MachineGuid hash, and the
   laptop keeps its own token, so one laptop can be turned off without affecting the rest.
2. Pilot in one or two schools. Compare answer quality, speed and cost against Ollama-only.
3. Update the architecture document. The app is no longer "no network at runtime": it is
   "works fully offline, and uses the network when present". *Done 16 Nov 2026: ADR-0013, 01 and
   09.*

## 8. Open decisions before rollout

1. **Student data sent to DeepSeek.** Online questions, with the textbook passages, would go to
   DeepSeek. DeepSeek's privacy policy says the data it collects is stored on servers in the
   People's Republic of China. The API's own terms are less clear on location and retention. For
   a product used by minors, this needs a decision from NavGurukul leadership, and perhaps the
   schools, before rollout. Options:
   - accept it and tell schools (the installer now tells whoever installs it),
   - send no student names or profile data, only the question (recommended in any case), or
   - route through a provider that hosts DeepSeek's open models elsewhere.
2. **Should students see which model answered?** For example, a small "online" indicator.
3. **Budget.** Agree a monthly DeepSeek spend limit, and decide what happens when it runs out.
   Today's design simply falls back to Ollama.
4. **Who owns the gateway?** Name the team and person who rotate keys, watch registrations and
   watch the spend alert.

## 9. Sources (checked October 2026)

- [Cloudflare Workers limits](https://developers.cloudflare.com/workers/platform/limits/)
- [Cloudflare Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/)
- [Cloudflare AI Gateway pricing](https://developers.cloudflare.com/ai-gateway/reference/pricing/)
- [Cloudflare AI Gateway: DeepSeek provider](https://developers.cloudflare.com/ai-gateway/providers/deepseek/)
- [Supabase Edge Functions limits](https://supabase.com/docs/guides/functions/limits)
- [Supabase pricing](https://supabase.com/pricing)
- [Supabase free project pausing](https://supabase.com/docs/guides/platform/free-project-pausing)
- [DeepSeek API models and pricing](https://api-docs.deepseek.com/quick_start/pricing)
- [DeepSeek privacy policy](https://chat.deepseek.com/downloads/DeepSeek%20Privacy%20Policy.html)

Prices and limits change. Check them again before signing up or committing a budget.
