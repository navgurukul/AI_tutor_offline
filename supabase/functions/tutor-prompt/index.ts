// The online (DeepSeek) prompt's live version, for laptops to fetch (supabase/README.md, "Online
// prompt"). A laptop asks with its own token from tutor-enroll:
//
//   GET /tutor-prompt?set=deepseek-v2&contract=1&channel=prod&min_version=7&have=3
//
// and gets the version tutor_prompt_active names for that set, contract and channel (#79):
//   channel      dev (a developer trying a change) or prod; none is prod, as every laptop
//                installed before channels asks
//   min_version  the prod version a release installer was built with: until a newer one is
//                live, the laptop gets that one, so a prompt reaches students with its release
//                and older laptops keep the live one
//   200 {template_set, version, contract, sha256, content: {modules, parts, context, interactions}}
//   304 when it is the version the laptop already has (have)
//   200 {version: null} when none is live: the laptop goes back to the prompt bundled in its app
// Any error leaves the laptop on the version it has, or on its bundled one; it never fails a
// question. The laptop checks sha256, the contract and the text itself before using it.
//
// One file with no local imports, so it can also be pasted into the dashboard's editor.

import { createClient, type SupabaseClient } from "jsr:@supabase/supabase-js@2";

interface PromptVersion {
  template_set: string;
  version: number;
  contract: number;
  modules: string[];
  parts: Record<string, string>;
  context: string;
  interactions: Record<string, string>;
  sha256: string;
}

// Read at most once a minute per set, contract, channel and min_version: a new active version
// reaches laptops within a minute of their next check, and thousands of laptops starting at 9 am
// read the table rarely.
const CACHE_TTL_MS = 60_000;
const cache = new Map<string, { at: number; value: PromptVersion | null }>();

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

function errorReply(status: number, message: string): Response {
  return Response.json({ error: { message } }, { status });
}

function bearerToken(req: Request): string | null {
  const header = req.headers.get("Authorization") ?? "";
  const match = header.match(/^Bearer\s+(\S+)$/i);
  return match ? match[1] : null;
}

// The same check as tutor-llm: a token of an enabled laptop.
async function knownDevice(db: SupabaseClient, tokenHash: string): Promise<boolean | "error"> {
  const { data, error } = await db
    .from("tutor_device_tokens")
    .select("tutor_devices!inner(device_id)")
    .eq("token_hash", tokenHash)
    .eq("tutor_devices.enabled", true)
    .maybeSingle();
  if (error) {
    console.error("tutor-prompt: token lookup failed", error.message);
    return "error";
  }
  return data !== null;
}

const VERSION_COLUMNS =
  "template_set, version, contract, modules, parts, context, interactions, sha256";

// The version a laptop gets: the live one, or the release's own (minVersion) while it is newer.
// A minVersion that is not a version of this set, contract and channel is ignored, so a wrong
// number leaves the laptop on the live version rather than without a prompt.
async function servedVersion(
  db: SupabaseClient,
  set: string,
  contract: number,
  channel: string,
  minVersion: number | null,
): Promise<PromptVersion | null | "error"> {
  const key = `${set}\u0000${contract}\u0000${channel}\u0000${minVersion ?? ""}`;
  const hit = cache.get(key);
  if (hit && performance.now() - hit.at < CACHE_TTL_MS) return hit.value;

  const { data: active, error: activeError } = await db
    .from("tutor_prompt_active")
    .select("version")
    .eq("template_set", set)
    .eq("contract", contract)
    .eq("channel", channel)
    .maybeSingle<{ version: number }>();
  if (activeError) {
    console.error("tutor-prompt: reading the active version failed", activeError.message);
    return hit?.value ?? "error";
  }
  let value: PromptVersion | null = null;
  const wanted = [minVersion, active?.version]
    .filter((v): v is number => typeof v === "number")
    .sort((a, b) => b - a);
  for (const version of wanted) {
    const { data, error } = await db
      .from("tutor_prompt_versions")
      .select(VERSION_COLUMNS)
      .eq("template_set", set)
      .eq("version", version)
      .eq("contract", contract)
      .eq("channel", channel)
      .maybeSingle<PromptVersion>();
    if (error) {
      console.error("tutor-prompt: reading the version failed", error.message);
      return hit?.value ?? "error";
    }
    if (data) {
      value = data;
      break;
    }
    console.warn(
      `tutor-prompt: ${set} v${version} is not a ${channel} version for contract ${contract}`,
    );
  }
  cache.set(key, { at: performance.now(), value });
  return value;
}

Deno.serve(async (req) => {
  if (req.method !== "GET") return errorReply(405, "GET only");

  const token = bearerToken(req);
  if (!token) return errorReply(401, "missing token");
  const db = database();
  const device = await knownDevice(db, await sha256Hex(token));
  if (device === "error") return errorReply(503, "the gateway could not check the token");
  if (!device) return errorReply(401, "token refused");

  const url = new URL(req.url);
  const set = url.searchParams.get("set") ?? "";
  const contract = Number(url.searchParams.get("contract"));
  const channel = url.searchParams.get("channel") || "prod";
  const minParam = url.searchParams.get("min_version");
  const minVersion = minParam === null || minParam === "" ? null : Number(minParam);
  const have = url.searchParams.get("have");
  if (!/^[a-z0-9][a-z0-9._-]{0,63}$/.test(set)) return errorReply(400, "set: expected a name");
  if (!Number.isInteger(contract) || contract < 1) {
    return errorReply(400, "contract: expected a positive number");
  }
  if (channel !== "dev" && channel !== "prod") {
    return errorReply(400, "channel: expected dev or prod");
  }
  if (minVersion !== null && (!Number.isInteger(minVersion) || minVersion < 1)) {
    return errorReply(400, "min_version: expected a positive number");
  }

  const found = await servedVersion(db, set, contract, channel, minVersion);
  if (found === "error") return errorReply(503, "the gateway could not read the prompt");
  if (found === null) return Response.json({ version: null });
  if (have !== null && have === String(found.version)) return new Response(null, { status: 304 });

  return Response.json({
    template_set: found.template_set,
    version: found.version,
    contract: found.contract,
    sha256: found.sha256,
    content: {
      modules: found.modules,
      parts: found.parts,
      context: found.context,
      interactions: found.interactions,
    },
  });
});
