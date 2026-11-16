// Registers a laptop and gives it its own token for tutor-llm.
//
//   POST /functions/v1/tutor-enroll
//   {"install_id": "...", "label": "DESKTOP-4F2K9"}   (the computer's name)
//   → 200 {"token": "tut_..."}
//
//   GET /functions/v1/tutor-enroll   with  Authorization: Bearer tut_...
//   → 200 the token works, 401 the gateway does not know it, 403 its laptop was turned off
//
// The launcher checks its token once a day with the GET and registers again on a 401, as after
// the database was reset.
//
// Anyone with the installer can register, so registering is limited instead: so many new
// laptops an hour (tutor_settings), and each laptop's own daily limit in tutor-llm.
//
// install_id is the same for every Windows user of a laptop, so registering the same install_id
// again adds a token and updates its name: each user's token keeps working, and the laptop keeps
// one usage history and one daily limit. A laptop that was turned off stays off: it gets a 403
// and no new token. The token is
// returned once and only its SHA-256 is stored, in tutor_device_tokens.
//
// The public IP the request came from (the school's router or a phone's hotspot, not the
// laptop's own address) is kept as enroll_ip and last_ip.
//
// One file with no local imports, so it can also be pasted into the dashboard's editor.

import { createClient, type SupabaseClient } from "jsr:@supabase/supabase-js@2";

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

// A laptop's token: "tut_" and 32 random bytes, base64url.
function newDeviceToken(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  const base64 = btoa(String.fromCharCode(...bytes));
  return "tut_" + base64.replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

// The caller's public IP, as Supabase's proxy puts it first in X-Forwarded-For. Anything that
// does not look like one is left out rather than failing the inet column.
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

function errorReply(status: number, message: string): Response {
  return Response.json({ error: { message } }, { status });
}

Deno.serve(async (req) => {
  if (req.method === "GET") return checkToken(req);
  if (req.method !== "POST") return errorReply(405, "GET or POST only");

  let body: { install_id?: unknown; label?: unknown };
  try {
    body = await req.json();
  } catch {
    return errorReply(400, "expected a JSON body");
  }
  const { install_id } = body;
  const label = typeof body.label === "string" ? body.label.trim().slice(0, 100) : "";
  if (typeof install_id !== "string" || !/^[\w-]{8,64}$/.test(install_id)) {
    return errorReply(400, "install_id must be 8 to 64 letters, digits, - or _");
  }
  if (!label) return errorReply(400, "label, the laptop's name, is required");

  const ip = clientIp(req);
  const db = database();
  const { data: existing, error: lookupError } = await db
    .from("tutor_devices")
    .select("device_id, enabled")
    .eq("install_id", install_id)
    .maybeSingle();
  if (lookupError) return failed("device lookup", lookupError.message);
  if (existing && !existing.enabled) {
    console.warn(`tutor-enroll: ${install_id} is turned off; no new token`);
    return errorReply(403, "this laptop is turned off for online answers");
  }

  const token = newDeviceToken();
  const tokenHash = await sha256Hex(token);

  if (existing) {
    const { error } = await db
      .from("tutor_devices")
      .update({ label, ...(ip ? { last_ip: ip } : {}) })
      .eq("device_id", existing.device_id);
    if (error) return failed("re-registering", error.message);
    const { error: tokenError } = await db
      .from("tutor_device_tokens")
      .insert({ token_hash: tokenHash, device_id: existing.device_id });
    if (tokenError) return failed("adding a token", tokenError.message);
    console.log(`tutor-enroll: ${install_id} registered again as ${label} from ${ip}`);
    return Response.json({ token });
  }

  const { data: settings, error: settingsError } = await db
    .from("tutor_settings")
    .select("max_new_devices_per_hour, default_daily_token_limit")
    .single();
  if (settingsError) return failed("settings lookup", settingsError.message);

  const hourAgo = new Date(Date.now() - 3600_000).toISOString();
  const { count, error: countError } = await db
    .from("tutor_devices")
    .select("device_id", { count: "exact", head: true })
    .gte("created_at", hourAgo);
  if (countError) return failed("rate check", countError.message);
  if ((count ?? 0) >= settings.max_new_devices_per_hour) {
    console.warn(`tutor-enroll: ${count} laptops registered in the last hour; refusing more`);
    return errorReply(429, "too many new laptops right now, try again later");
  }

  const { data: device, error: insertError } = await db
    .from("tutor_devices")
    .insert({
      install_id,
      label,
      daily_token_limit: settings.default_daily_token_limit,
      enroll_ip: ip,
      last_ip: ip,
    })
    .select("device_id")
    .single();
  if (insertError) return failed("registering", insertError.message);
  const { error: tokenError } = await db
    .from("tutor_device_tokens")
    .insert({ token_hash: tokenHash, device_id: device.device_id });
  if (tokenError) return failed("adding a token", tokenError.message);

  console.log(`tutor-enroll: ${install_id} registered as ${label} from ${ip}`);
  return Response.json({ token });
});

function failed(step: string, message: string): Response {
  console.error(`tutor-enroll: ${step} failed`, message);
  return errorReply(500, "could not register, try again later");
}

// Whether a laptop's token still works, without spending anything: the launcher's daily check.
async function checkToken(req: Request): Promise<Response> {
  const match = (req.headers.get("Authorization") ?? "").match(/^Bearer\s+(\S+)$/i);
  if (!match) return errorReply(401, "missing token");
  const { data, error } = await database()
    .from("tutor_device_tokens")
    .select("tutor_devices!inner(enabled)")
    .eq("token_hash", await sha256Hex(match[1]))
    .maybeSingle<{ tutor_devices: { enabled: boolean } }>();
  if (error) return failed("token lookup", error.message);
  if (!data) return errorReply(401, "token refused");
  if (!data.tutor_devices.enabled) {
    return errorReply(403, "this laptop is turned off for online answers");
  }
  return Response.json({ ok: true });
}
