// Telemetry sync for a laptop: the zip interval, rows applied to Postgres, signed upload URLs, and
// listing or deleting that laptop's own files in the private `telemetry` bucket. Nothing else.
//
//   POST /functions/v1/telemetry-sync   Authorization: Bearer tut_...   (the laptop's tutor-enroll token)
//   {"action": "config"}                         → {"zip_every_n": 20, "device_id": "...", "protocol": 2}
//   {"action": "sync_batch", "source_id": "<uuid>", "batch_id": 12, "drained": false,
//    "ops": [{"t": "turns", "op": "upsert", "key": ["<turn_id>"], "row": {...}},
//            {"t": "events", "op": "delete", "key": [42]}]}
//                                                → {"status": "applied" | "stale", "last_batch_id": 12}
//        The batch is applied whole or not at all, in order. A batch whose number is not above the last
//        applied for that source is ignored ("stale"), so a repeated or delayed request does no harm.
//   {"action": "sync_purge", "source_id": "<uuid>", "batch_id": 13, "digests": ["<sha256 hex>"]}
//                                                → the same; deletes the rows of deleted profiles
//   {"action": "upload_url", "file": "export", "timestamp": "20261229T130000123Z"}
//                                                → {"url": "<signed upload URL>", "path": "<device>/<name>"}
//        A zip may not be overwritten (the timestamp is part of its name). {"file": "telemetry.db"} is
//        still answered for apps that upload the database file; the current app does not.
//   {"action": "list"}                           → {"files": [{"name", "updated_at", "size"}]}
//   {"action": "prune", "keep": 2}               → deletes all but the newest `keep` zips
//   {"action": "delete", "names": ["export-....zip"]}
//
// The token is the one tutor-enroll gave: it is looked up by its SHA-256 in tutor_device_tokens, and
// a laptop that was turned off (tutor_devices.enabled = false) gets 403 for everything. The device_id
// is always the one from that lookup, never from the request: the Postgres functions take it as an
// argument and write it into every row, and the folder is always the laptop's own. Only the five
// known tables are accepted. The service_role key stays here, on the server: the laptop never has it.
//
// One file with no local imports, so it can also be pasted into the dashboard's editor.

import { createClient, type SupabaseClient } from "jsr:@supabase/supabase-js@2";

const BUCKET = "telemetry";
const DATABASE = "telemetry.db";
const ZIP_NAME = /^export-\d{8}T\d{6}\d{3}Z\.zip$/;
const STAMP = /^\d{8}T\d{6}\d{3}Z$/;
const DEFAULT_ZIP_EVERY_N = 20;

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DIGEST = /^[0-9a-f]{64}$/;
const KEY_SIZE: Record<string, number> = {
  turns: 1,
  sessions: 1,
  events: 1,
  retrieval_hits: 2,
  turn_memory_used: 2,
};
const MAX_BODY_CHARS = 1_000_000;
const MAX_OPS = 500;
const MAX_DIGESTS = 200;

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

function reply(status: number, body: unknown): Response {
  return Response.json(body, { status });
}

function failed(step: string, message: string): Response {
  console.error(`telemetry-sync: ${step} failed`, message);
  return reply(500, { error: { message: "could not complete, try again later" } });
}

// What a Postgres function refused: 42501 is a laptop turned off meanwhile, 22xxx and 23xxx are data
// it will never take as it is (422, so the laptop sets that row aside); the rest is ours to retry.
function rpcFailed(step: string, error: { code?: string; message: string }): Response {
  const code = error.code ?? "";
  if (code === "42501") return reply(403, { error: { message: "this laptop is turned off" } });
  if (code.startsWith("22") || code.startsWith("23")) {
    console.error(`telemetry-sync: ${step} refused`, code);
    return reply(422, { error: { message: "the rows cannot be stored as they are" } });
  }
  return failed(step, error.message);
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// A message about the first thing wrong with a request's source and batch number, or null.
function badSequence(body: Record<string, unknown>): string | null {
  if (typeof body.source_id !== "string" || !UUID.test(body.source_id)) return "source_id must be a uuid";
  if (typeof body.batch_id !== "number" || !Number.isSafeInteger(body.batch_id) || body.batch_id < 1) {
    return "batch_id must be a whole number from 1";
  }
  return null;
}

// A message about the first thing wrong with the operations, or null. Only the five known tables,
// a key of the right size, and a row object for every upsert.
function badOps(ops: unknown): string | null {
  if (!Array.isArray(ops) || ops.length > MAX_OPS) return `ops must be a list of at most ${MAX_OPS}`;
  for (const op of ops) {
    if (!isObject(op) || typeof op.t !== "string" || !(op.t in KEY_SIZE)) return "unknown table";
    if (op.op !== "upsert" && op.op !== "delete") return "op must be upsert or delete";
    if (!Array.isArray(op.key) || op.key.length !== KEY_SIZE[op.t]) return "bad key";
    if (op.key.some((k) => !(typeof k === "string" || (typeof k === "number" && Number.isSafeInteger(k))))) {
      return "bad key";
    }
    if (op.op === "upsert" && !isObject(op.row)) return "an upsert needs a row";
  }
  return null;
}

// The device_id of an enabled laptop, or the response to send instead.
async function authenticate(req: Request, db: SupabaseClient): Promise<string | Response> {
  const match = (req.headers.get("Authorization") ?? "").match(/^Bearer\s+(\S+)$/i);
  if (!match) return reply(401, { error: { message: "missing token" } });
  const { data, error } = await db
    .from("tutor_device_tokens")
    .select("device_id, tutor_devices!inner(enabled)")
    .eq("token_hash", await sha256Hex(match[1]))
    .maybeSingle<{ device_id: string; tutor_devices: { enabled: boolean } }>();
  if (error) return failed("token lookup", error.message);
  if (!data) return reply(401, { error: { message: "token refused" } });
  if (!data.tutor_devices.enabled) return reply(403, { error: { message: "this laptop is turned off" } });
  return data.device_id;
}

// The N for a laptop: its own row of telemetry_sync_settings, then telemetry_sync_defaults (a laptop
// without a row, such as one whose row could not be made), then 20.
async function zipEveryN(db: SupabaseClient, deviceId: string): Promise<number> {
  const own = await db
    .from("telemetry_sync_settings")
    .select("zip_every_n_turns")
    .eq("device_id", deviceId)
    .maybeSingle<{ zip_every_n_turns: number }>();
  if (own.data?.zip_every_n_turns) return own.data.zip_every_n_turns;
  const fallback = await db
    .from("telemetry_sync_defaults")
    .select("zip_every_n_turns")
    .maybeSingle<{ zip_every_n_turns: number }>();
  return fallback.data?.zip_every_n_turns ?? DEFAULT_ZIP_EVERY_N;
}

async function listFiles(db: SupabaseClient, deviceId: string) {
  const { data, error } = await db.storage.from(BUCKET).list(deviceId, {
    limit: 1000,
    sortBy: { column: "name", order: "asc" },
  });
  if (error) throw new Error(error.message);
  return (data ?? []).filter((f) => f.name === DATABASE || ZIP_NAME.test(f.name)).map((f) => ({
    name: f.name,
    updated_at: f.updated_at ?? null,
    size: (f.metadata as { size?: number } | null)?.size ?? null,
  }));
}

async function remove(db: SupabaseClient, deviceId: string, names: string[]): Promise<void> {
  if (names.length === 0) return;
  const { error } = await db.storage.from(BUCKET).remove(names.map((n) => `${deviceId}/${n}`));
  if (error) throw new Error(error.message);
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return reply(405, { error: { message: "POST only" } });
  let body: Record<string, unknown>;
  try {
    const text = await req.text();
    if (text.length > MAX_BODY_CHARS) return reply(413, { error: { message: "request too large" } });
    const parsed = JSON.parse(text);
    if (!isObject(parsed)) throw new Error("not an object");
    body = parsed;
  } catch {
    return reply(400, { error: { message: "expected a JSON body" } });
  }

  const db = database();
  const who = await authenticate(req, db);
  if (who instanceof Response) return who;
  const deviceId = who;

  try {
    switch (body.action) {
      case "config":
        return reply(200, { zip_every_n: await zipEveryN(db, deviceId), device_id: deviceId, protocol: 2 });

      case "sync_batch": {
        const problem = badSequence(body) ?? badOps(body.ops);
        if (problem) return reply(400, { error: { message: problem } });
        const { data, error } = await db.rpc("telemetry_apply_batch", {
          p_device_id: deviceId,
          p_source_id: body.source_id,
          p_batch_id: body.batch_id,
          p_ops: body.ops,
          p_drained: body.drained === true,
        });
        if (error) return rpcFailed("sync_batch", error);
        return reply(200, data);
      }

      case "sync_purge": {
        const digests = body.digests;
        const problem = badSequence(body) ??
          (!Array.isArray(digests) || digests.length > MAX_DIGESTS ||
              digests.some((d) => typeof d !== "string" || !DIGEST.test(d))
            ? "digests must be a list of SHA-256 hex strings"
            : null);
        if (problem) return reply(400, { error: { message: problem } });
        const { data, error } = await db.rpc("telemetry_purge_profiles", {
          p_device_id: deviceId,
          p_source_id: body.source_id,
          p_batch_id: body.batch_id,
          p_digests: digests,
        });
        if (error) return rpcFailed("sync_purge", error);
        return reply(200, data);
      }

      case "upload_url": {
        let name: string;
        if (body.file === DATABASE) {
          name = DATABASE;
        } else if (body.file === "export" && typeof body.timestamp === "string" && STAMP.test(body.timestamp)) {
          name = `export-${body.timestamp}.zip`;
        } else {
          return reply(400, { error: { message: "file must be telemetry.db, or export with a timestamp" } });
        }
        const path = `${deviceId}/${name}`;
        const { data, error } = await db.storage.from(BUCKET).createSignedUploadUrl(path, {
          upsert: name === DATABASE,
        });
        if (error) return failed("signing", error.message);
        return reply(200, { url: data.signedUrl, path });
      }

      case "list":
        return reply(200, { files: await listFiles(db, deviceId) });

      case "prune": {
        const keep = body.keep;
        if (typeof keep !== "number" || !Number.isInteger(keep) || keep < 0 || keep > 100) {
          return reply(400, { error: { message: "keep must be a whole number from 0 to 100" } });
        }
        const zips = (await listFiles(db, deviceId)).map((f) => f.name).filter((n) => ZIP_NAME.test(n)).sort();
        const old = keep === 0 ? zips : zips.slice(0, Math.max(0, zips.length - keep));
        await remove(db, deviceId, old);
        return reply(200, { deleted: old });
      }

      case "delete": {
        const names = body.names;
        if (!Array.isArray(names) || names.some((n) => typeof n !== "string" || !(n === DATABASE || ZIP_NAME.test(n)))) {
          return reply(400, { error: { message: "names must be telemetry.db or export-*.zip files" } });
        }
        await remove(db, deviceId, names as string[]);
        return reply(200, { deleted: names });
      }

      default:
        return reply(400, { error: { message: "unknown action" } });
    }
  } catch (error) {
    return failed(String(body.action), error instanceof Error ? error.message : String(error));
  }
});
