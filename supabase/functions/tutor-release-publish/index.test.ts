// tutor-release-publish (#149). Runs on Node 24, no install needed:
//   node --test supabase/functions/tutor-release-publish/index.test.ts
import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { generateKeyPairSync, sign } from "node:crypto";
import { handle, restStore, type Row, type SaveRow, type Settings, type Stored, URL_PREFIX } from "./index.ts";

mock.method(console, "log", () => {});
mock.method(console, "error", () => {});

const SECRET = "s".repeat(40);
const { publicKey, privateKey } = generateKeyPairSync("ed25519");
const PUBLIC = publicKey.export({ format: "der", type: "spki" }).subarray(-32).toString("base64");
const URL = `${URL_PREFIX}installer-1.1.0-test1/AITutor-app-1.1.0-abc1234-windows.zip`;

function releaseText(variant: string, extra: Record<string, unknown> = {}): string {
  return JSON.stringify({
    version: "1.1.0", platform: "windows", variant, runtime_id: "rt-a",
    sha256: "0".repeat(64), size_bytes: 9, min_supported_version: "", ...extra,
  }, null, 2) + "\n";
}

function signed(text: string): { release_json: string; signature: string } {
  return { release_json: text, signature: sign(null, Buffer.from(text), privateKey).toString("base64") };
}

function setup(
  extra: Partial<Settings> = {},
  already: Stored[] = [],
): { settings: Settings; saved: SaveRow[][] } {
  const saved: SaveRow[][] = [];
  return {
    saved,
    settings: { secret: SECRET, publicKey: PUBLIC, urlPrefix: URL_PREFIX,
      stored: async () => already, save: async (rows) => { saved.push(rows); }, ...extra },
  };
}

function post(body: unknown, token = SECRET): Request {
  return new Request("https://x.supabase.co/functions/v1/tutor-release-publish", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

const BODY = {
  releases: [signed(releaseText("online")), signed(releaseText("lite"))],
  url: URL, track: "dev", rollout_percent: 100, notes: "installer-1.1.0-dev1",
};

test("saves one row per signed release text, columns from the signed text", async () => {
  const { settings, saved } = setup();
  const reply = await handle(post(BODY), settings);
  assert.equal(reply.status, 200);
  assert.deepEqual((await reply.json()).saved.map((r: Row) => r.variant), ["online", "lite"]);
  const [online, lite] = saved[0];
  assert.equal(online.release_json, BODY.releases[0].release_json); // the exact signed bytes
  assert.equal(online.version, "1.1.0");
  assert.equal(online.runtime_id, "rt-a");
  assert.equal(online.min_supported_version, null);
  assert.equal(online.url, URL);
  assert.equal(online.rollout_percent, 100);
  assert.equal(online.notes, "installer-1.1.0-dev1");
  assert.equal(online.track, "dev");
  assert.equal(lite.variant, "lite");
});

test("rollout defaults to 0", async () => {
  const { settings, saved } = setup();
  const { rollout_percent: _, ...body } = BODY;
  assert.equal((await handle(post(body), settings)).status, 200);
  assert.equal(saved[0][0].rollout_percent, 0);
});

test("refuses a wrong or missing secret, and works only once one is set", async () => {
  assert.equal((await handle(post(BODY, "x".repeat(40)), setup().settings)).status, 401);
  assert.equal((await handle(post(BODY), setup({ secret: "" }).settings)).status, 503);
  const get = new Request("https://x/tutor-release-publish");
  assert.equal((await handle(get, setup().settings)).status, 405);
});

test("refuses a signature that is not the release key's", async () => {
  const { settings, saved } = setup();
  const other = generateKeyPairSync("ed25519").privateKey;
  const text = releaseText("online");
  const forged = { release_json: text, signature: sign(null, Buffer.from(text), other).toString("base64") };
  const reply = await handle(post({ ...BODY, releases: [forged] }), settings);
  assert.equal(reply.status, 400);
  assert.match((await reply.json()).error.message, /signature does not match/);
  // Changing one byte after signing is refused too.
  const changed = { ...BODY.releases[0], release_json: text.replace("rt-a", "rt-b") };
  assert.equal((await handle(post({ ...BODY, releases: [changed] }), settings)).status, 400);
  assert.equal(saved.length, 0);
});

test("without a public key set it skips the signature check (laptops still check)", async () => {
  const { settings } = setup({ publicKey: "" });
  const text = releaseText("online");
  const other = generateKeyPairSync("ed25519").privateKey;
  const unsigned = { release_json: text, signature: sign(null, Buffer.from(text), other).toString("base64") };
  assert.equal((await handle(post({ ...BODY, releases: [unsigned] }), settings)).status, 200);
});

test("refuses a download address outside this repository's releases", async () => {
  const { settings } = setup();
  for (const url of [
    "https://evil.example.org/AITutor-app.zip",
    "http://github.com/navgurukul/AI_tutor_offline/releases/download/t/a.zip",
    `${URL_PREFIX}t/../../x/a.zip`,
    `${URL_PREFIX}t/a.exe`,
  ]) {
    assert.equal((await handle(post({ ...BODY, url }), settings)).status, 400, url);
  }
});

test("refuses bad bodies", async () => {
  const { settings, saved } = setup();
  const cases: unknown[] = [
    { ...BODY, releases: [] },
    { ...BODY, rollout_percent: 150 },
    { ...BODY, track: "all" },
    { ...BODY, track: undefined },
    { ...BODY, rollout_percent: "100" },
    { ...BODY, releases: [BODY.releases[0], BODY.releases[0]] },
    { ...BODY, releases: [signed("not json")] },
    { ...BODY, releases: [signed(releaseText("online", { version: "1.1" }))] },
    { ...BODY, releases: [signed(releaseText("beta"))] },
    { ...BODY, releases: [{ release_json: releaseText("online"), signature: "c2ln" }] },
  ];
  for (const body of cases) assert.equal((await handle(post(body), settings)).status, 400);
  assert.equal(saved.length, 0);
});

test("a failed save is a 503 with the reason", async () => {
  const { settings } = setup({ save: async () => { throw new Error("23514 check failed"); } });
  const reply = await handle(post(BODY), settings);
  assert.equal(reply.status, 503);
  assert.match((await reply.json()).error.message, /23514/);
});

function storedRows(track: string, rollouts: number[]): Stored[] {
  return rollouts.map((rollout_percent, i) => ({ version: "1.1.0", platform: "windows",
    variant: i ? "lite" : "online", track, release_json: BODY.releases[i].release_json,
    rollout_percent }));
}

test("the same package again (a re-run) updates its rows but keeps the stored rollout", async () => {
  // A dev row stopped at 0 is not put back to 100, and a prod row raised to 50 is not reset to 0.
  for (const [track, asked, stored] of [["dev", 100, 0], ["prod", 0, 50]] as const) {
    const { settings, saved } = setup({}, storedRows(track, [stored, stored]));
    const reply = await handle(post({ ...BODY, track, rollout_percent: asked, notes: "again" }), settings);
    assert.equal(reply.status, 200);
    assert.deepEqual((await reply.json()).saved.map((r: Row) => r.rollout_percent), [stored, stored]);
    assert.equal(saved.length, 1);
    assert.equal(saved[0].length, 2);
    for (const row of saved[0]) {
      assert.ok(!("rollout_percent" in row)); // not written at all, so the stored one stays
      assert.equal(row.notes, "again");
    }
  }
});

test("a re-run that finds only one row adds the other at the requested rollout", async () => {
  const { settings, saved } = setup({}, storedRows("dev", [25]));
  const reply = await handle(post(BODY), settings);
  assert.deepEqual((await reply.json()).saved.map((r: Row) => r.rollout_percent), [25, 100]);
  assert.deepEqual(saved.map((rows) => rows.map((r) => [r.variant, r.rollout_percent])),
    [[["online", undefined]], [["lite", 100]]]);
});

test("another package under a version the track has is refused: bump the version", async () => {
  const old = releaseText("online", { sha256: "1".repeat(64) });
  const already = [{ version: "1.1.0", platform: "windows", variant: "online", track: "dev",
    release_json: old, rollout_percent: 0 }];
  const { settings, saved } = setup({}, already);
  const reply = await handle(post(BODY), settings);
  assert.equal(reply.status, 409);
  assert.match((await reply.json()).error.message, /Bump the version/);
  assert.equal(saved.length, 0);
  // The same version on the other track is no conflict.
  const prod = setup({}, [{ ...already[0], track: "prod" }]);
  assert.equal((await handle(post(BODY), prod.settings)).status, 200);
});

test("restStore reads the keys and upserts on version, platform, variant, track", async () => {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetcher = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return init.method === "POST" ? new Response(null, { status: 201 }) : Response.json([]);
  }) as unknown as typeof fetch;
  const row = { version: "1.1.0", track: "dev" } as Row;
  await restStore("https://x.supabase.co/", "sb_secret_abc", fetcher).stored([row]);
  await restStore("https://x.supabase.co", "sb_secret_abc", fetcher).save([row]);
  await restStore("https://x.supabase.co", "eyJhbGc", fetcher).save([]);
  assert.equal(calls[0].url, "https://x.supabase.co/rest/v1/tutor_app_releases" +
    "?select=version,platform,variant,track,release_json,rollout_percent&version=in.(1.1.0)&track=in.(dev)");
  assert.equal(calls[1].url,
    "https://x.supabase.co/rest/v1/tutor_app_releases?on_conflict=version,platform,variant,track");
  const h1 = calls[1].init.headers as Record<string, string>;
  const h2 = calls[2].init.headers as Record<string, string>;
  assert.equal(h1.apikey, "sb_secret_abc");
  assert.equal(h1.Authorization, undefined);
  assert.match(h1.Prefer, /merge-duplicates/);
  assert.equal(h2.Authorization, "Bearer eyJhbGc");
  const failing = (async () => new Response("bad", { status: 400 })) as unknown as typeof fetch;
  await assert.rejects(restStore("https://x", "k", failing).save([row]), /400 bad/);
  await assert.rejects(restStore("https://x", "k", failing).stored([row]), /400 bad/);
});
