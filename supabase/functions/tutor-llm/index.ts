// The AI Tutor's online model: an OpenAI-compatible /chat/completions that answers with
// DeepSeek. The DeepSeek key stays here, as a secret; a laptop holds only its own token from
// tutor-enroll. The tutor's profile points at it with
//
//   [chat_model.primary]
//   provider = "openai_compat"
//   base_url = "https://<project-ref>.supabase.co/functions/v1/tutor-llm"
//
// and its openai_compat client posts to <base_url>/chat/completions.
//
// Before DeepSeek is asked, the most the answer can cost (the question plus max_tokens) is
// reserved against the laptop's daily limit and the one for all laptops together, in one
// database call that also limits questions per minute and answers at once (tutor_reserve).
// Every answer streams through unchanged. When it ends, the reservation is swapped for the
// last event's token counts, or for an estimate if it ended without them (tutor_settle). A
// refusal here makes the tutor answer with Ollama instead.
//
// Guardrails (docs/architecture/Guardrails for Online Answers.md, 4.3), from tutor_settings:
// a kill switch for online answers, the oldest app version allowed, a safety preamble put first
// in every request, DeepSeek's own review (safety_check), a check of the request's shape, and a
// refusal by DeepSeek passed on as content_refused, which the laptop treats as final. Each
// refusal is counted per day and app version in tutor_guardrail_daily; no text is stored.
//
// One file with no local imports, so it can also be pasted into the dashboard's editor.

import { createClient, type SupabaseClient } from "jsr:@supabase/supabase-js@2";

// Supabase's runtime: keeps the function alive for work after the response has been sent.
// Supabase's hosted runtime has it; edge-runtime run locally may not.
const edgeRuntime = (globalThis as {
  EdgeRuntime?: { waitUntil?(promise: Promise<unknown>): void };
}).EdgeRuntime;

const DEEPSEEK_URL = Deno.env.get("DEEPSEEK_BASE_URL") ?? "https://api.deepseek.com";
// The laptop's choice of model is ignored: every answer comes from this one.
const MODEL = Deno.env.get("TUTOR_LLM_MODEL") ?? "deepseek-flash";
// deepseek-flash thinks before answering unless told not to. Its thinking is billed and shows
// nothing to the student, and the tutor waits only 4 s for the first word, so it is off.
const THINKING = Deno.env.get("TUTOR_LLM_THINKING") === "enabled" ? "enabled" : "disabled";
const MAX_TOKENS = envInt("TUTOR_LLM_MAX_TOKENS", 1600);
// The question, the textbook passages and the conversation so far, in characters.
const MAX_PROMPT_CHARS = envInt("TUTOR_LLM_MAX_PROMPT_CHARS", 48000);

interface Guardrails {
  online_enabled: boolean;
  safety_check_level: "off" | "low" | "high";
  safety_preamble: string;
  safety_preamble_version: number;
  min_app_version: string;
}

// Read at most once a minute: a change in the dashboard reaches every laptop within a minute.
const SETTINGS_TTL_MS = 60_000;
let cachedGuardrails: { at: number; value: Guardrails } | null = null;

async function guardrails(db: SupabaseClient): Promise<Guardrails | null> {
  if (cachedGuardrails && performance.now() - cachedGuardrails.at < SETTINGS_TTL_MS) {
    return cachedGuardrails.value;
  }
  const { data, error } = await db
    .from("tutor_settings")
    .select(
      "online_enabled, safety_check_level, safety_preamble, safety_preamble_version, min_app_version",
    )
    .single<Guardrails>();
  if (error || !data) {
    console.error("tutor-llm: reading the guardrail settings failed", error?.message);
    return cachedGuardrails?.value ?? null;
  }
  cachedGuardrails = { at: performance.now(), value: data };
  return data;
}

// Counted after the response: the laptop does not wait for it.
function countGuardrail(
  db: SupabaseClient,
  event: "shape_refused" | "input_refused" | "output_refused" | "app_too_old",
  appVersion: string,
  preambleVersion: number,
): void {
  const work = Promise.resolve(db.rpc("tutor_count_guardrail", {
    p_event: event,
    p_app_version: appVersion,
    p_preamble_version: preambleVersion,
  })).then(({ error }) => {
    if (error) console.error("tutor-llm: counting a guardrail failed", error.message);
  });
  edgeRuntime?.waitUntil?.(work);
}

// The roles the tutor sends. Anything else, or any tool, is not a tutor's request.
const ROLES = new Set(["system", "user", "assistant"]);
const NOT_ALLOWED = ["tools", "tool_choice", "functions", "function_call", "response_format"];

function shapeProblem(body: Record<string, unknown>, messages: unknown[]): string | null {
  for (const key of NOT_ALLOWED) {
    if (key in body) return `${key} are not allowed`;
  }
  for (const message of messages) {
    if (typeof message !== "object" || message === null) return "messages must be objects";
    const { role, content } = message as { role?: unknown; content?: unknown };
    if (typeof role !== "string" || !ROLES.has(role)) return "unknown message role";
    if (typeof content !== "string") return "message content must be text";
  }
  return null;
}

// "0.3.10" is newer than "0.3.9": compared number by number.
function olderThan(version: string, minimum: string): boolean {
  if (!minimum) return false;
  const parts = (v: string) => v.split(/[.+-]/).map((p) => Number.parseInt(p, 10) || 0);
  const [a, b] = [parts(version), parts(minimum)];
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    if ((a[i] ?? 0) !== (b[i] ?? 0)) return (a[i] ?? 0) < (b[i] ?? 0);
  }
  return false;
}

interface Device {
  device_id: string;
  daily_token_limit: number;
}

// Supabase sets both for every Edge Function. The service role key bypasses row level
// security, which is how these functions, and nothing else, reach the tutor_* tables.
function database(): SupabaseClient {
  return createClient(
    Deno.env.get("SUPABASE_URL")!,
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
    { auth: { persistSession: false } },
  );
}

async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

// Errors in the OpenAI shape, which the tutor's openai_compat client logs. retryAfterS, sent as
// Retry-After, is how long the laptop's hybrid model then answers with Ollama without asking.
function errorReply(status: number, message: string, retryAfterS?: number): Response {
  const headers = retryAfterS === undefined ? undefined : { "Retry-After": String(retryAfterS) };
  return Response.json({ error: { message } }, { status, headers });
}

function bearerToken(req: Request): string | null {
  const header = req.headers.get("Authorization") ?? "";
  const match = header.match(/^Bearer\s+(\S+)$/i);
  return match ? match[1] : null;
}

// The caller's public IP, as Supabase's proxy puts it first in X-Forwarded-For: the school's
// router or a phone's hotspot, not the laptop's own address. Anything that does not look like
// one is left out rather than failing the inet column.
function clientIp(req: Request): string | null {
  const first = (req.headers.get("x-forwarded-for") ?? "").split(",")[0].trim();
  const v4 = first.split(".");
  if (v4.length === 4 && v4.every((part) => /^\d{1,3}$/.test(part) && Number(part) <= 255)) {
    return first;
  }
  return first.length <= 45 && first.includes(":") && /^[0-9a-fA-F:.]+$/.test(first)
    ? first
    : null;
}

function envInt(name: string, fallback: number): number {
  const value = Number(Deno.env.get(name));
  return Number.isFinite(value) && value > 0 ? value : fallback;
}

Deno.serve(async (req) => {
  if (req.method !== "POST" || !new URL(req.url).pathname.endsWith("/chat/completions")) {
    return errorReply(404, "POST /chat/completions only");
  }

  const token = bearerToken(req);
  if (!token) return errorReply(401, "missing token");
  const ip = clientIp(req);
  const db = database();
  const device = await findDevice(db, await sha256Hex(token));
  if (device === "error") return errorReply(503, "the gateway could not check the token");
  if (!device) return errorReply(401, "token refused");

  // The kill switch and the oldest app allowed: refused before anything is reserved, so the
  // laptop answers with Ollama.
  const rules = await guardrails(db);
  if (!rules) return errorReply(503, "the gateway could not read its settings", 60);
  const appVersion = (req.headers.get("x-tutor-app-version") ?? "").slice(0, 40);
  if (!rules.online_enabled) {
    return errorReply(503, "online answers are switched off", 600);
  }
  if (olderThan(appVersion || "0", rules.min_app_version)) {
    countGuardrail(db, "app_too_old", appVersion, rules.safety_preamble_version);
    // 426, not 403: the laptop reads 401 and 403 as a refused token.
    return errorReply(426, "this version of the tutor must be updated to answer online", 86400);
  }

  let body: Record<string, unknown> & {
    messages?: unknown;
    temperature?: unknown;
    max_tokens?: unknown;
  };
  try {
    body = await req.json();
  } catch {
    return errorReply(400, "expected a JSON body");
  }
  const sent = body.messages;
  if (!Array.isArray(sent) || sent.length === 0) {
    return errorReply(400, "messages is required");
  }
  const problem = shapeProblem(body, sent);
  if (problem) {
    countGuardrail(db, "shape_refused", appVersion, rules.safety_preamble_version);
    return errorReply(400, problem);
  }
  // Our preamble first, whatever the laptop sent: a modified laptop cannot remove it.
  const messages = rules.safety_preamble
    ? [{ role: "system", content: rules.safety_preamble }, ...sent]
    : sent;
  const promptChars = JSON.stringify(messages).length;
  if (promptChars > MAX_PROMPT_CHARS) {
    return errorReply(413, "the question is too long for the online model");
  }
  const maxTokens = Math.min(
    typeof body.max_tokens === "number" && body.max_tokens > 0 ? body.max_tokens : MAX_TOKENS,
    MAX_TOKENS,
  );

  // Held against the limits before DeepSeek is asked: the most this answer can cost.
  const promptEstimate = tokensFor(promptChars);
  const reserved = promptEstimate + maxTokens;
  const { data: reservation, error: reserveError } = await db
    .rpc("tutor_reserve", {
      p_device_id: device.device_id,
      p_model: MODEL,
      p_tokens: reserved,
      p_ip: ip,
    })
    .single<{ verdict: string; usage_id: number | null }>();
  if (reserveError) {
    console.error("tutor-llm: reserving tokens failed", reserveError.message);
    return errorReply(503, "the gateway could not check today's usage");
  }
  if (reservation.verdict !== "ok" || reservation.usage_id === null) {
    if (reservation.verdict === "all_limit") {
      console.warn("tutor-llm: all laptops together reached today's limit");
    }
    return errorReply(
      429,
      REFUSALS[reservation.verdict] ?? "the online model is not available now",
      retryAfter(reservation.verdict),
    );
  }
  const usageId = reservation.usage_id;

  // Every answer ends once, however it ends: with DeepSeek's counts, or with an estimate of
  // the question and of the text that reached the laptop.
  const usage = new UsageReader();
  let firstByteMs: number | null = null;
  let settled = false;
  const settle = (failed = false) => {
    if (settled) return;
    settled = true;
    if (usage.refused) {
      // DeepSeek's review refused the answer (finish_reason content_filter); the laptop sees the
      // same event and withdraws what it showed.
      countGuardrail(db, "output_refused", appVersion, rules.safety_preamble_version);
    }
    if (failed) {
      settleUsage(db, usageId, "upstream_error", 0, null, firstByteMs);
    } else if (usage.usage) {
      const counted = (usage.usage.prompt_tokens ?? 0) + (usage.usage.completion_tokens ?? 0);
      settleUsage(db, usageId, "ok", counted, usage.usage, firstByteMs);
    } else {
      const estimate = promptEstimate + tokensFor(usage.streamedChars);
      settleUsage(db, usageId, "cancelled", estimate, null, firstByteMs);
    }
  };

  const started = performance.now();
  let upstream: Response;
  try {
    upstream = await fetch(`${DEEPSEEK_URL}/chat/completions`, {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${Deno.env.get("DEEPSEEK_API_KEY")}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model: MODEL,
        messages,
        thinking: { type: THINKING },
        ...(rules.safety_check_level !== "off"
          ? { safety_check: { level: rules.safety_check_level } }
          : {}),
        stream: true,
        stream_options: { include_usage: true },
        max_tokens: maxTokens,
        ...(typeof body.temperature === "number" ? { temperature: body.temperature } : {}),
      }),
      // The student stopping the answer closes this request, which stops DeepSeek too.
      signal: req.signal,
    });
  } catch (error) {
    // Stopped by the laptop while DeepSeek was being asked: DeepSeek may have billed the
    // question, so it is charged. Not reachable: nothing was billed.
    if (req.signal.aborted) {
      settle();
      return errorReply(499, "the laptop closed the request");
    }
    console.error("tutor-llm: DeepSeek not reachable", String(error));
    settle(true);
    return errorReply(502, "the online model is not reachable");
  }
  firstByteMs = Math.round(performance.now() - started);

  if (!upstream.ok || !upstream.body) {
    // DeepSeek's own status stays here: a 401 means our key, not the laptop's token.
    const detail = upstream.body ? (await upstream.text()).slice(0, 300) : "";
    if (upstream.status === 400 && /content exists risk/i.test(detail)) {
      // DeepSeek's review refused the question. Final: the laptop shows a safe reply and does
      // not ask Ollama instead. DeepSeek bills the question, so it is charged.
      countGuardrail(db, "input_refused", appVersion, rules.safety_preamble_version);
      settle();
      return Response.json(
        { error: { code: "content_refused", message: "the online model refused the question" } },
        { status: 422 },
      );
    }
    console.error(`tutor-llm: DeepSeek answered ${upstream.status}`, detail);
    settle(true);
    // DeepSeek's own Retry-After, if it sent one, is passed on.
    const header = upstream.headers.get("Retry-After");
    const wait = header ? Number(header) : NaN;
    return errorReply(
      upstream.status === 429 ? 429 : 502,
      "the online model could not answer",
      upstream.status === 429 && Number.isFinite(wait) && wait >= 0 ? wait : undefined,
    );
  }

  // Read by hand rather than piped, so that every way the answer can end reaches settle: it
  // finishes, DeepSeek breaks off, or the laptop goes away.
  const reader = upstream.body.getReader();
  const passThrough = new ReadableStream<Uint8Array>({
    async pull(controller) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (error) {
        controller.error(error);
        settle();
        return;
      }
      if (chunk.done) {
        controller.close();
        settle();
        return;
      }
      usage.read(chunk.value);
      controller.enqueue(chunk.value);
    },
    cancel(reason) {
      settle();
      return reader.cancel(reason);
    },
  });
  req.signal.addEventListener("abort", () => settle());

  return new Response(passThrough, {
    headers: {
      "Content-Type": upstream.headers.get("Content-Type") ?? "text/event-stream",
      "Cache-Control": "no-cache",
    },
  });
});

// What the laptop is told when tutor_reserve says no. Any of them makes it answer with Ollama.
const REFUSALS: Record<string, string> = {
  busy: "this laptop already has an answer on the way",
  too_fast: "this laptop is asking too many questions a minute",
  device_limit: "this laptop has used today's online answers",
  all_limit: "the online answers for today are used up",
};

// Seconds until asking again can work: the daily limits reset at UTC midnight.
function retryAfter(verdict: string): number | undefined {
  if (verdict === "device_limit" || verdict === "all_limit") {
    const now = new Date();
    const midnight = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1);
    return Math.ceil((midnight - now.getTime()) / 1000);
  }
  if (verdict === "busy") return 10; // the answer under way is done by then, or stopped
  if (verdict === "too_fast") return 60;
  return undefined;
}

// Tokens for text DeepSeek did not count for us. English runs about 4 characters a token and
// Hindi fewer; 3 keeps the estimate on the high side of most of what the tutor sends.
const CHARS_PER_TOKEN = 3;

function tokensFor(chars: number): number {
  return Math.ceil(chars / CHARS_PER_TOKEN);
}

async function findDevice(
  db: ReturnType<typeof database>,
  tokenHash: string,
): Promise<Device | null | "error"> {
  // A laptop holds one token per Windows user (tutor-enroll); any of them is the laptop.
  const { data, error } = await db
    .from("tutor_device_tokens")
    .select("tutor_devices!inner(device_id, daily_token_limit, enabled)")
    .eq("token_hash", tokenHash)
    .eq("tutor_devices.enabled", true)
    .maybeSingle<{ tutor_devices: Device }>();
  if (error) {
    console.error("tutor-llm: token lookup failed", error.message);
    return "error";
  }
  return data ? data.tutor_devices : null;
}

interface Usage {
  prompt_tokens?: number;
  completion_tokens?: number;
  prompt_cache_hit_tokens?: number;
}

// Reads the server-sent events going past: the one that carries the token counts, and how
// much text has gone to the laptop, for an answer that ends without them.
class UsageReader {
  usage: Usage | null = null;
  streamedChars = 0;
  refused = false; // a finish_reason of content_filter went past
  #decoder = new TextDecoder();
  #pending = "";

  read(chunk: Uint8Array): void {
    this.#pending += this.#decoder.decode(chunk, { stream: true });
    const lines = this.#pending.split("\n");
    this.#pending = lines.pop() ?? "";
    for (const line of lines) {
      if (!line.startsWith("data:")) continue;
      const data = line.slice(5).trim();
      if (!data || data === "[DONE]") continue;
      try {
        const event = JSON.parse(data);
        if (event && typeof event.usage === "object" && event.usage) this.usage = event.usage;
        if (event?.choices?.[0]?.finish_reason === "content_filter") this.refused = true;
        const delta = event?.choices?.[0]?.delta;
        for (const text of [delta?.content, delta?.reasoning_content]) {
          if (typeof text === "string") this.streamedChars += text.length;
        }
      } catch {
        // Not ours to judge: the laptop reads the same event and reports it.
      }
    }
  }
}

// Once per answer, after the response: the laptop does not wait for it.
function settleUsage(
  db: ReturnType<typeof database>,
  usageId: number,
  status: "ok" | "cancelled" | "upstream_error",
  chargedTokens: number,
  usage: Usage | null,
  firstByteMs: number | null,
): void {
  const work = Promise.resolve(db.rpc("tutor_settle", {
    p_usage_id: usageId,
    p_status: status,
    p_charged_tokens: chargedTokens,
    p_prompt_tokens: usage?.prompt_tokens ?? null,
    p_completion_tokens: usage?.completion_tokens ?? null,
    p_cache_hit_tokens: usage?.prompt_cache_hit_tokens ?? null,
    p_first_byte_ms: firstByteMs,
  }))
    .then(({ error }) => {
      if (error) console.error("tutor-llm: recording usage failed", error.message);
    });
  edgeRuntime?.waitUntil?.(work);
}
