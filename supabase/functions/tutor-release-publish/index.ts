// Adds a release's rows to tutor_app_releases, for GitHub Actions on an installer tag (#149,
// supabase/README.md "Tracks: dev and prod"), so a tag push alone reaches the laptops.
//
//   POST /tutor-release-publish
//   Authorization: Bearer <PROMPT_PUBLISH_SECRET>
//   {"releases": [{"release_json": "<exact text CI signed>", "signature": "<base64>"}, ...],
//    "url": "https://github.com/navgurukul/AI_tutor_offline/releases/download/<tag>/<zip>",
//    "track": "prod", "rollout_percent": 0, "notes": "installer-1.1.0"}
//
//   200 {"saved": [{"version": "1.1.0", "platform": "windows", "variant": "online",
//                   "track": "prod", "rollout_percent": 0}, ...]}
//   409 that version is already on the track with another package: bump the version
//
// track is dev or prod, as CI decided from the tag's commit (main: prod; dev: dev). Laptops
// get only their own track's rows (tutor-release).
//
// The same secret as tutor-prompt-publish, held only by GitHub Actions; set
// RELEASE_PUBLISH_SECRET to give releases their own. With it a caller can only add rows for a
// package on this repository's GitHub releases, signed with the release key: version, platform,
// variant and runtime are read from the signed text, never from the request, and with
// AITUTOR_RELEASE_PUBLIC_KEY set (base64 of the raw 32-byte Ed25519 key) a signature that does
// not match is refused. Laptops check the signature themselves too, with the key in their app.
//
// The same package again (a re-run job) updates its rows (url, signature, notes) but never the
// rollout: rollout_percent is only for a new row, and the reply gives the stored one. A row
// someone paused stays paused. Another package under a version the track already has is
// refused: laptops on that version would never take it, so the version must go up.
//
// One file with no imports, so it can also be pasted into the dashboard's editor.

export const URL_PREFIX = "https://github.com/navgurukul/AI_tutor_offline/releases/download/";

export interface Row {
  release_json: string;
  signature: string;
  url: string;
  version: string;
  platform: string;
  variant: string;
  runtime_id: string;
  min_supported_version: string | null;
  track: string;
  rollout_percent: number;
  notes: string;
}

/** A row as it is written. Without rollout_percent, a row already there keeps its own. */
export type SaveRow = Omit<Row, "rollout_percent"> & { rollout_percent?: number };

/** A stored row's key, package and rollout, to tell a re-run from a reused version. */
export interface Stored {
  version: string;
  platform: string;
  variant: string;
  track: string;
  release_json: string;
  rollout_percent: number;
}

export interface Settings {
  secret: string;
  publicKey: string; // "" skips the server-side signature check
  urlPrefix: string;
  stored: (rows: Row[]) => Promise<Stored[]>; // the rows already saved under these keys
  save: (rows: SaveRow[]) => Promise<void>; // every row given has the same fields
}

function errorReply(status: number, message: string): Response {
  return Response.json({ error: { message } }, { status });
}

function bearerToken(req: Request): string | null {
  const header = req.headers.get("Authorization") ?? "";
  const match = header.match(/^Bearer\s+(\S+)$/i);
  return match ? match[1] : null;
}

// Compares in a time that does not depend on where the strings differ.
function sameSecret(given: string, expected: string): boolean {
  const a = new TextEncoder().encode(given);
  const b = new TextEncoder().encode(expected);
  let diff = a.length ^ b.length;
  for (let i = 0; i < Math.max(a.length, b.length); i++) diff |= (a[i] ?? 0) ^ (b[i] ?? 0);
  return diff === 0;
}

function fromBase64(text: string): Uint8Array {
  const raw = atob(text);
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export async function signatureMatches(
  publicKey: string,
  text: string,
  signature: string,
): Promise<boolean> {
  try {
    const key = await crypto.subtle.importKey(
      "raw",
      fromBase64(publicKey),
      { name: "Ed25519" },
      false,
      ["verify"],
    );
    return await crypto.subtle.verify(
      { name: "Ed25519" },
      key,
      fromBase64(signature),
      new TextEncoder().encode(text),
    );
  } catch {
    return false;
  }
}

const VERSION = /^\d+\.\d+\.\d+$/;
const SIGNATURE = /^[A-Za-z0-9+/]{86}==$/;

// The row for one signed release text, or why it is refused.
function rowFor(
  item: unknown,
  url: string,
  track: string,
  rollout: number,
  notes: string,
): Row | string {
  if (typeof item !== "object" || item === null) return "releases: expected objects";
  const { release_json, signature } = item as Record<string, unknown>;
  if (typeof release_json !== "string" || release_json.length > 20000) {
    return "release_json: expected the signed text";
  }
  if (typeof signature !== "string" || !SIGNATURE.test(signature.trim())) {
    return "signature: expected a base64 Ed25519 signature";
  }
  let parsed: Record<string, unknown>;
  try {
    parsed = JSON.parse(release_json);
  } catch {
    return "release_json: not JSON";
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return "release_json: expected an object";
  }
  const { version, platform, variant, runtime_id, min_supported_version } = parsed;
  if (typeof version !== "string" || !VERSION.test(version)) return "release_json: no version";
  if (platform !== "windows" && platform !== "macos") return "release_json: no platform";
  if (variant !== "online" && variant !== "lite") return "release_json: no variant";
  if (typeof runtime_id !== "string" || !runtime_id) return "release_json: no runtime_id";
  const minimum = typeof min_supported_version === "string" && min_supported_version
    ? min_supported_version
    : null;
  return {
    release_json,
    signature: signature.trim(),
    url,
    version,
    platform,
    variant,
    runtime_id,
    min_supported_version: minimum,
    track,
    rollout_percent: rollout,
    notes,
  };
}

export async function handle(req: Request, settings: Settings): Promise<Response> {
  if (req.method !== "POST") return errorReply(405, "POST only");
  if (settings.secret.length < 32) {
    console.error("tutor-release-publish: PROMPT_PUBLISH_SECRET is not set (32+ characters)");
    return errorReply(503, "publishing is not set up on this project");
  }
  const token = bearerToken(req);
  if (!token || !sameSecret(token, settings.secret)) return errorReply(401, "secret refused");

  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return errorReply(400, "expected a JSON body");
  }
  if (typeof body !== "object" || body === null) return errorReply(400, "expected a JSON object");

  const { releases, url, track, rollout_percent, notes } = body;
  if (!Array.isArray(releases) || releases.length < 1 || releases.length > 4) {
    return errorReply(400, "releases: expected 1 to 4 signed release texts");
  }
  if (
    typeof url !== "string" || !url.startsWith(settings.urlPrefix) ||
    !/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+\.zip$/.test(url.slice(settings.urlPrefix.length))
  ) {
    return errorReply(400, `url: expected a zip under ${settings.urlPrefix}`);
  }
  if (track !== "dev" && track !== "prod") return errorReply(400, "track: expected dev or prod");
  const rollout = rollout_percent ?? 0;
  if (typeof rollout !== "number" || !Number.isInteger(rollout) || rollout < 0 || rollout > 100) {
    return errorReply(400, "rollout_percent: expected 0 to 100");
  }
  if (notes !== undefined && (typeof notes !== "string" || notes.length > 500)) {
    return errorReply(400, "notes: expected text of at most 500 characters");
  }

  const rows: Row[] = [];
  for (const item of releases) {
    const row = rowFor(item, url, track, rollout, (notes as string | undefined) ?? "");
    if (typeof row === "string") return errorReply(400, row);
    if (
      settings.publicKey &&
      !(await signatureMatches(settings.publicKey, row.release_json, row.signature))
    ) {
      return errorReply(400, `${row.variant}: the signature does not match the release key`);
    }
    if (rows.some((r) => r.platform === row.platform && r.variant === row.variant)) {
      return errorReply(400, `${row.variant}: given twice`);
    }
    rows.push(row);
  }

  const packageOf = (text: string) => {
    try {
      return String(JSON.parse(text).sha256 ?? "");
    } catch {
      return "";
    }
  };
  const added: SaveRow[] = [];
  const kept: SaveRow[] = [];
  try {
    const already = new Map<Row, Stored>();
    for (const old of await settings.stored(rows)) {
      const row = rows.find((r) =>
        r.version === old.version && r.platform === old.platform && r.variant === old.variant &&
        r.track === old.track
      );
      if (!row) continue;
      if (packageOf(old.release_json) !== packageOf(row.release_json)) {
        return errorReply(
          409,
          `${row.version} is already on ${row.track} (${row.variant}) with another package: ` +
            "laptops on it would never take this one. Bump the version in backend/pyproject.toml " +
            "and tag again.",
        );
      }
      already.set(row, old);
    }
    // A row already there is written without its rollout, not with the one just read: a rollout
    // someone changes in between is kept too.
    for (const row of rows) {
      const old = already.get(row);
      if (!old) {
        added.push(row);
        continue;
      }
      const { rollout_percent: _asked, ...rest } = row;
      kept.push(rest);
      row.rollout_percent = old.rollout_percent; // what the reply says
    }
    // Apart, since one upsert writes the same columns for all its rows.
    if (kept.length) await settings.save(kept);
    if (added.length) await settings.save(added);
  } catch (error) {
    console.error("tutor-release-publish: saving failed", String(error));
    return errorReply(503, `could not save the rows: ${String(error).slice(0, 300)}`);
  }
  console.log(`tutor-release-publish: saved ${rows.map((r) => `${r.version}/${r.variant}/${r.track}`)}`);
  return Response.json({
    saved: rows.map(({ version, platform, variant, track, rollout_percent }) => ({
      version,
      platform,
      variant,
      track,
      rollout_percent,
    })),
  });
}

// Reads and upserts through PostgREST with the service role key the function already has.
export function restStore(
  baseUrl: string,
  key: string,
  fetcher: typeof fetch = fetch,
): Pick<Settings, "stored" | "save"> {
  const table = `${baseUrl.replace(/\/$/, "")}/rest/v1/tutor_app_releases`;
  const headers: Record<string, string> = { apikey: key, "Content-Type": "application/json" };
  if (key.startsWith("ey")) headers.Authorization = `Bearer ${key}`; // a legacy JWT key
  return {
    async stored(rows) {
      if (rows.length === 0) return [];
      const one = (field: keyof Row) => encodeURIComponent([...new Set(rows.map((r) => r[field]))].join(","));
      const reply = await fetcher(
        `${table}?select=version,platform,variant,track,release_json,rollout_percent` +
          `&version=in.(${one("version")})&track=in.(${one("track")})`,
        { headers },
      );
      if (!reply.ok) throw new Error(`${reply.status} ${await reply.text()}`);
      return await reply.json();
    },
    async save(rows) {
      const reply = await fetcher(`${table}?on_conflict=version,platform,variant,track`, {
        method: "POST",
        headers: { ...headers, Prefer: "resolution=merge-duplicates,return=minimal" },
        body: JSON.stringify(rows),
      });
      if (!reply.ok) throw new Error(`${reply.status} ${await reply.text()}`);
    },
  };
}

// Serves only in Supabase (Deno); importing this file under Node, for the tests, starts nothing.
interface DenoGlobal {
  env: { get(name: string): string | undefined };
  serve(handler: (req: Request) => Promise<Response>): unknown;
}
const deno = (globalThis as { Deno?: DenoGlobal }).Deno;
if (deno) {
  const env = (name: string) => deno.env.get(name) ?? "";
  const settings: Settings = {
    secret: env("RELEASE_PUBLISH_SECRET") || env("PROMPT_PUBLISH_SECRET"),
    publicKey: env("AITUTOR_RELEASE_PUBLIC_KEY"),
    urlPrefix: env("RELEASE_URL_PREFIX") || URL_PREFIX,
    ...restStore(env("SUPABASE_URL"), env("SUPABASE_SERVICE_ROLE_KEY")),
  };
  deno.serve((req) => handle(req, settings));
}
