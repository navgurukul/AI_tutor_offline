// Registers a laptop and gives it its own token for tutor-llm.
//
//   POST /functions/v1/tutor-enroll
//   {"install_id": "...", "label": "Ravi's laptop"}
//   → 200 {"token": "tut_..."}
//
// Anyone with the installer can register, so registering is limited instead: so many new
// laptops an hour (tutor_settings), and each laptop's own daily limit in tutor-llm.
//
// Registering the same install_id again replaces its token and name, so a reinstalled laptop
// keeps its usage history and its old token stops working. A laptop that was turned off stays
// off. The token is returned once and only its SHA-256 is stored.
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

function errorReply(status: number, message: string): Response {
  return Response.json({ error: { message } }, { status });
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return errorReply(405, "POST only");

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

  const db = database();
  const { data: existing, error: lookupError } = await db
    .from("tutor_devices")
    .select("device_id")
    .eq("install_id", install_id)
    .maybeSingle();
  if (lookupError) return failed("device lookup", lookupError.message);

  const token = newDeviceToken();
  const tokenHash = await sha256Hex(token);

  if (existing) {
    const { error } = await db
      .from("tutor_devices")
      .update({ label, token_hash: tokenHash })
      .eq("device_id", existing.device_id);
    if (error) return failed("re-registering", error.message);
    console.log(`tutor-enroll: ${install_id} registered again as ${label}`);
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

  const { error: insertError } = await db.from("tutor_devices").insert({
    install_id,
    label,
    token_hash: tokenHash,
    daily_token_limit: settings.default_daily_token_limit,
  });
  if (insertError) return failed("registering", insertError.message);

  console.log(`tutor-enroll: ${install_id} registered as ${label}`);
  return Response.json({ token });
});

function failed(step: string, message: string): Response {
  console.error(`tutor-enroll: ${step} failed`, message);
  return errorReply(500, "could not register, try again later");
}
