// Whether a laptop should update MITRA, and to what (#149; supabase/README.md, "App updates").
// The laptop's updater asks every 3 hours, with its gateway token when it has one:
//
//   GET /tutor-release?install_id=<id>&version=1.0.0&platform=windows&variant=online
//                      &track=prod&runtimes=<id>,<id>&skip=<version>,<version>
//
//   track     dev or prod, which the installer wrote (update_track in launcher.json): only that
//             track's releases are served. Missing: prod, as every laptop installed before
//             tracks is
//   runtimes  the runtime ids installed on the laptop: a release that needs another is left out
//             (phase 1 updates the app only). Missing or empty: no release is left out for this
//   skip      the versions the laptop rolled back (its bad.json): left out
//
//   204  no update for this laptop: updates are off for every laptop (tutor_settings) or for this
//        one (tutor_devices), or no release is newer, on the laptop's track and channel 'all', not left out above, not
//        paused, for this laptop's version (min_supported_version) and has it in its rollout
//   200  {"manifest_contract": 1, "release_json": "...", "signature": "...", "url": "https://..."}
//        the newest such release: release_json is the exact text CI signed, and the laptop checks
//        the signature before it downloads anything
//
// The rollout picks the same laptops each time for one version, tokenless ones included:
// the first 8 hex digits of sha256(install_id + ":" + version), as a number, % 100 < rollout_percent.
// Raising the percent keeps every laptop already in.
//
// One file with no imports, so it can also be pasted into the dashboard's editor. It reads the
// tables through PostgREST with fetch, so `node --test` runs its tests (index.test.ts) as is.

export const MANIFEST_CONTRACT = 1;

export interface Release {
  version: string;
  runtime_id: string;
  track: string; // dev or prod
  channel: string;
  release_json: string;
  signature: string;
  url: string;
  rollout_percent: number;
  paused: boolean;
  min_supported_version: string | null;
}

/** What the function reads. restStore() is the real one; the tests use a fake. */
export interface Store {
  /** tutor_settings.updates_enabled: false when the row is missing. */
  updatesEnabled(): Promise<boolean>;
  /** updates_enabled of the laptop's tutor_devices rows: by install ID, and by token if given. */
  deviceSwitches(installId: string, tokenHash: string | null): Promise<boolean[]>;
  releases(platform: string, variant: string): Promise<Release[]>;
}

const VERSION = /^\d+\.\d+\.\d+$/;
const INSTALL_ID = /^[\w-]{8,64}$/; // as tutor-enroll accepts
const RUNTIME_ID = /^[A-Za-z0-9._-]{1,64}$/; // as the table accepts
const MAX_LIST = 50;
const NO_STORE = { "Cache-Control": "no-store" };

/** [1, 0, 10] for "1.0.10", so 1.0.10 is newer than 1.0.9; null for anything else. */
export function parseVersion(text: string | null | undefined): number[] | null {
  return typeof text === "string" && VERSION.test(text) ? text.split(".").map(Number) : null;
}

export function compareVersions(a: number[], b: number[]): number {
  for (let i = 0; i < 3; i++) if (a[i] !== b[i]) return a[i] - b[i];
  return 0;
}

export async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** The laptop's bucket for this release, 0 to 99. */
export async function rolloutBucket(installId: string, version: string): Promise<number> {
  return parseInt((await sha256Hex(`${installId}:${version}`)).slice(0, 8), 16) % 100;
}

/** What the laptop says it cannot take: null runtimes means it did not say. */
export interface Refusals {
  runtimes: Set<string> | null;
  skip: Set<string>;
}

/** The newest release this laptop may install, or null. A release it would refuse (another
 *  runtime, a version it rolled back) is left out, and a paused or not-yet-rolled-out one leaves
 *  an older one that is newer than the laptop's still on offer. Only the laptop's own track (dev
 *  or prod) is served, and in it only channel 'all' until phase 2 brings a list of pilot
 *  laptops. */
export async function pickRelease(
  releases: Release[],
  installId: string,
  installed: number[],
  refusals: Refusals = { runtimes: null, skip: new Set() },
  track = "prod",
): Promise<Release | null> {
  const newer = releases
    .filter((release) => release.track === track && release.channel === "all" && !refusals.skip.has(release.version) &&
      (refusals.runtimes === null || refusals.runtimes.has(release.runtime_id)))
    .map((release) => ({ release, version: parseVersion(release.version) }))
    .filter((r): r is { release: Release; version: number[] } =>
      r.version !== null && compareVersions(r.version, installed) > 0)
    .sort((a, b) => compareVersions(b.version, a.version));
  for (const { release } of newer) {
    if (release.paused) continue;
    const minimum = parseVersion(release.min_supported_version);
    if (minimum && compareVersions(installed, minimum) < 0) continue;
    if (await rolloutBucket(installId, release.version) >= release.rollout_percent) continue;
    return release;
  }
  return null;
}

function errorReply(status: number, message: string): Response {
  return Response.json({ error: { message } }, { status, headers: NO_STORE });
}

function noUpdate(): Response {
  return new Response(null, { status: 204, headers: NO_STORE });
}

/** A comma list whose every item matches; null for a missing or empty parameter, and "bad"
 *  for one that does not match. */
function list(value: string | null, item: RegExp): Set<string> | null | "bad" {
  if (value === null || value === "") return null;
  const items = value.split(",");
  return items.length <= MAX_LIST && items.every((part) => item.test(part)) ? new Set(items) : "bad";
}

function bearerToken(req: Request): string | null {
  const match = (req.headers.get("Authorization") ?? "").match(/^Bearer\s+(\S+)$/i);
  return match ? match[1] : null;
}

export async function handle(req: Request, store: Store): Promise<Response> {
  if (req.method !== "GET") return errorReply(405, "GET only");
  const query = new URL(req.url).searchParams;
  const installId = query.get("install_id") ?? "";
  const installed = parseVersion(query.get("version"));
  const platform = query.get("platform") ?? "";
  const variant = query.get("variant") ?? "";
  if (!INSTALL_ID.test(installId)) {
    return errorReply(400, "install_id must be 8 to 64 letters, digits, - or _");
  }
  if (!installed) return errorReply(400, "version: expected major.minor.patch");
  if (platform !== "windows" && platform !== "macos") {
    return errorReply(400, "platform: expected windows or macos");
  }
  if (variant !== "online" && variant !== "lite") {
    return errorReply(400, "variant: expected online or lite");
  }
  const runtimes = list(query.get("runtimes"), RUNTIME_ID);
  if (runtimes === "bad") return errorReply(400, "runtimes: expected runtime ids, comma separated");
  const skip = list(query.get("skip"), VERSION);
  if (skip === "bad") return errorReply(400, "skip: expected versions, comma separated");
  const track = query.get("track") || "prod";
  if (track !== "dev" && track !== "prod") return errorReply(400, "track: expected dev or prod");

  const token = bearerToken(req);
  try {
    if (!(await store.updatesEnabled())) return noUpdate();
    const switches = await store.deviceSwitches(installId, token ? await sha256Hex(token) : null);
    if (switches.includes(false)) return noUpdate();
    const release = await pickRelease(await store.releases(platform, variant), installId, installed,
      { runtimes, skip: skip ?? new Set() }, track);
    if (!release) return noUpdate();
    console.log(`tutor-release: ${release.version} (${track}) for ${installId} on ${query.get("version")}`);
    return Response.json({
      manifest_contract: MANIFEST_CONTRACT,
      release_json: release.release_json,
      signature: release.signature,
      url: release.url,
    }, { headers: NO_STORE });
  } catch (error) {
    // The laptop tries again in 15 minutes.
    console.error("tutor-release: lookup failed", error instanceof Error ? error.message : error);
    return errorReply(503, "the release lookup failed");
  }
}

const RELEASE_COLUMNS = "version,runtime_id,track,channel,release_json,signature,url," +
  "rollout_percent,paused,min_supported_version";

/** The tables through PostgREST, with the service role key, as supabase-js would read them. */
export function restStore(baseUrl: string, key: string, fetcher: typeof fetch = fetch): Store {
  async function rows<T>(path: string): Promise<T[]> {
    const response = await fetcher(`${baseUrl}/rest/v1/${path}`, {
      headers: { apikey: key, Authorization: `Bearer ${key}`, Accept: "application/json" },
    });
    if (!response.ok) {
      throw new Error(`${path.split("?")[0]}: ${response.status} ${await response.text()}`);
    }
    return await response.json() as T[];
  }
  return {
    async updatesEnabled() {
      const found = await rows<{ updates_enabled: boolean }>(
        "tutor_settings?select=updates_enabled&limit=1");
      return found[0]?.updates_enabled === true;
    },
    async deviceSwitches(installId, tokenHash) {
      const byId = await rows<{ updates_enabled: boolean }>(
        `tutor_devices?select=updates_enabled&install_id=eq.${encodeURIComponent(installId)}`);
      const byToken = tokenHash
        ? await rows<{ tutor_devices: { updates_enabled: boolean } | null }>(
          `tutor_device_tokens?select=tutor_devices(updates_enabled)&token_hash=eq.${tokenHash}`)
        : [];
      return [
        ...byId.map((row) => row.updates_enabled),
        ...byToken.flatMap((row) => row.tutor_devices ? [row.tutor_devices.updates_enabled] : []),
      ];
    },
    releases(platform, variant) {
      return rows<Release>(`tutor_app_releases?select=${RELEASE_COLUMNS}` +
        `&platform=eq.${platform}&variant=eq.${variant}`);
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
  const store = restStore(deno.env.get("SUPABASE_URL")!, deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
  deno.serve((req) => handle(req, store));
}
