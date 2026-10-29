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
// Every answer streams through unchanged. On the way past, the last event's token counts are
// read and recorded against the laptop, and the laptop's daily total is checked before the
// next question. A refusal here makes the tutor answer with Ollama instead.
//
// One file with no local imports, so it can also be pasted into the dashboard's editor.

import { createClient, type SupabaseClient } from "jsr:@supabase/supabase-js@2";

// Supabase's runtime: keeps the function alive for work after the response has been sent.
declare const EdgeRuntime: { waitUntil(promise: Promise<unknown>): void };

const DEEPSEEK_URL = Deno.env.get("DEEPSEEK_BASE_URL") ?? "https://api.deepseek.com";
// The laptop's choice of model is ignored: every answer comes from this one.
const MODEL = Deno.env.get("TUTOR_LLM_MODEL") ?? "deepseek-flash";
// deepseek-flash thinks before answering unless told not to. Its thinking is billed and shows
// nothing to the student, and the tutor waits only 4 s for the first word, so it is off.
const THINKING = Deno.env.get("TUTOR_LLM_THINKING") === "enabled" ? "enabled" : "disabled";
const MAX_TOKENS = envInt("TUTOR_LLM_MAX_TOKENS", 1024);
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

// Errors in the OpenAI shape, which the tutor's openai_compat client logs.
function errorReply(status: number, message: string): Response {
  return Response.json({ error: { message } }, { status });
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

  const { data: today, error: todayError } = await db
    .rpc("tutor_today", { p_device_id: device.device_id })
    .single<{ device_tokens: number; all_tokens: number; all_limit: number }>();
  if (todayError) {
    console.error("tutor-llm: daily usage lookup failed", todayError.message);
    return errorReply(503, "the gateway could not check today's usage");
  }
  if (today.device_tokens >= device.daily_token_limit) {
    return errorReply(429, "this laptop has used today's online answers");
  }
  if (today.all_tokens >= today.all_limit) {
    console.warn(`tutor-llm: all laptops together reached today's ${today.all_limit} tokens`);
    return errorReply(429, "the online answers for today are used up");
  }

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
  if (JSON.stringify(messages).length > MAX_PROMPT_CHARS) {
    return errorReply(413, "the question is too long for the online model");
  }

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
        max_tokens: Math.min(
          typeof body.max_tokens === "number" ? body.max_tokens : MAX_TOKENS,
          MAX_TOKENS,
        ),
        ...(typeof body.temperature === "number" ? { temperature: body.temperature } : {}),
      }),
      // The student stopping the answer closes this request, which stops DeepSeek too.
      signal: req.signal,
    });
  } catch (error) {
    console.error("tutor-llm: DeepSeek not reachable", String(error));
    return errorReply(502, "the online model is not reachable");
  }
  const firstByteMs = Math.round(performance.now() - started);

  if (!upstream.ok || !upstream.body) {
    // DeepSeek's own status stays here: a 401 means our key, not the laptop's token.
    const detail = upstream.body ? (await upstream.text()).slice(0, 300) : "";
    console.error(`tutor-llm: DeepSeek answered ${upstream.status}`, detail);
    record(db, device.device_id, null, firstByteMs, "upstream_error", ip);
    return errorReply(upstream.status === 429 ? 429 : 502, "the online model could not answer");
  }

  const usage = new UsageReader();
  // The answer ends once: with its token counts, or with the laptop closing the connection.
  let ended = false;
  const end = () => {
    if (ended) return;
    ended = true;
    record(db, device.device_id, usage.usage, firstByteMs, usage.usage ? "ok" : "cancelled", ip);
  };
  const passThrough = new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      controller.enqueue(chunk);
      usage.read(chunk);
    },
    flush: end,
  });
  req.signal.addEventListener("abort", end);

  return new Response(upstream.body.pipeThrough(passThrough), {
    headers: {
      "Content-Type": upstream.headers.get("Content-Type") ?? "text/event-stream",
      "Cache-Control": "no-cache",
    },
  });
});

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

// Reads the server-sent events going past for the one that carries the token counts.
class UsageReader {
  usage: Usage | null = null;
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
      } catch {
        // Not ours to judge: the laptop reads the same event and reports it.
      }
    }
  }
}

// Once per answer, after the response: the laptop does not wait for it.
function record(
  db: ReturnType<typeof database>,
  deviceId: string,
  usage: Usage | null,
  firstByteMs: number,
  status: "ok" | "cancelled" | "upstream_error",
  ip: string | null,
): void {
  const work = Promise.resolve(db.rpc("tutor_record_usage", {
    p_device_id: deviceId,
    p_model: MODEL,
    p_prompt_tokens: usage?.prompt_tokens ?? null,
    p_completion_tokens: usage?.completion_tokens ?? null,
    p_cache_hit_tokens: usage?.prompt_cache_hit_tokens ?? null,
    p_first_byte_ms: firstByteMs,
    p_status: status,
    p_ip: ip,
  }))
    .then(({ error }) => {
      if (error) console.error("tutor-llm: recording usage failed", error.message);
    });
  EdgeRuntime.waitUntil(work);
}
