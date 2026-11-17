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

  let body: { messages?: unknown; temperature?: unknown; max_tokens?: unknown };
  try {
    body = await req.json();
  } catch {
    return errorReply(400, "expected a JSON body");
  }
  const messages = body.messages;
  if (!Array.isArray(messages) || messages.length === 0) {
    return errorReply(400, "messages is required");
  }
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
