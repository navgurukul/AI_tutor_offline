// Telemetry sync for a laptop: the zip interval, signed upload URLs, and listing or deleting
// that laptop's own files in the private `telemetry` bucket. Nothing else.
//
//   POST /functions/v1/telemetry-sync   Authorization: Bearer tut_...   (the laptop's tutor-enroll token)
//   {"action": "config"}                         → {"zip_every_n": 20, "device_id": "..."}
//   {"action": "upload_url", "file": "telemetry.db"}
//   {"action": "upload_url", "file": "export", "timestamp": "20261229T130000123Z"}
//                                                → {"url": "<signed upload URL>", "path": "<device>/<name>"}
//        The database may be overwritten; a zip may not (the timestamp is part of its name).
//   {"action": "list"}                           → {"files": [{"name", "updated_at", "size"}]}
//   {"action": "prune", "keep": 2}               → deletes all but the newest `keep` zips
//   {"action": "delete", "names": ["export-....zip"]}
//
// The token is the one tutor-enroll gave: it is looked up by its SHA-256 in tutor_device_tokens, and
// a laptop that was turned off (tutor_devices.enabled = false) gets 403 for everything. The folder
// is always the laptop's own device_id from that lookup; a name from the request never contains a
// path. The service_role key stays here, on the server: the laptop never has it.
//
// One file with no local imports, so it can also be pasted into the dashboard's editor.

import { createClient, type SupabaseClient } from "jsr:@supabase/supabase-js@2";

const BUCKET = "telemetry";
const DATABASE = "telemetry.db";
const ZIP_NAME = /^export-\d{8}T\d{6}\d{3}Z\.zip$/;
const STAMP = /^\d{8}T\d{6}\d{3}Z$/;
const DEFAULT_ZIP_EVERY_N = 20;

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

async function zipEveryN(db: SupabaseClient, deviceId: string): Promise<number> {
  const { data } = await db
    .from("telemetry_sync_settings")
    .select("device_id, zip_every_n_turns")
    .or(`device_id.eq.${deviceId},device_id.is.null`);
  const own = data?.find((row) => row.device_id === deviceId);
  const global = data?.find((row) => row.device_id === null);
  return own?.zip_every_n_turns ?? global?.zip_every_n_turns ?? DEFAULT_ZIP_EVERY_N;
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
    body = await req.json();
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
        return reply(200, { zip_every_n: await zipEveryN(db, deviceId), device_id: deviceId });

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
