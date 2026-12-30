// tutor-release-publish (#149). Runs on Node 24, no install needed:
//   node --test supabase/functions/tutor-release-publish/index.test.ts
import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { generateKeyPairSync, sign } from "node:crypto";
import { handle, restSave, type Row, type Settings, URL_PREFIX } from "./index.ts";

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

function setup(extra: Partial<Settings> = {}): { settings: Settings; saved: Row[][] } {
  const saved: Row[][] = [];
  return {
    saved,
    settings: { secret: SECRET, publicKey: PUBLIC, urlPrefix: URL_PREFIX,
      save: async (rows) => { saved.push(rows); }, ...extra },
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
  url: URL, rollout_percent: 100, notes: "installer-1.1.0-test1",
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
  assert.equal(online.notes, "installer-1.1.0-test1");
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

test("restSave upserts on version, platform, variant with the right key headers", async () => {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetcher = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return new Response(null, { status: 201 });
  }) as unknown as typeof fetch;
  await restSave("https://x.supabase.co/", "sb_secret_abc", fetcher)([]);
  await restSave("https://x.supabase.co", "eyJhbGc", fetcher)([]);
  assert.equal(calls[0].url,
    "https://x.supabase.co/rest/v1/tutor_app_releases?on_conflict=version,platform,variant");
  const h0 = calls[0].init.headers as Record<string, string>;
  const h1 = calls[1].init.headers as Record<string, string>;
  assert.equal(h0.apikey, "sb_secret_abc");
  assert.equal(h0.Authorization, undefined);
  assert.match(h0.Prefer, /merge-duplicates/);
  assert.equal(h1.Authorization, "Bearer eyJhbGc");
  const failing = (async () => new Response("bad", { status: 400 })) as unknown as typeof fetch;
  await assert.rejects(restSave("https://x", "k", failing)([]), /400 bad/);
});
