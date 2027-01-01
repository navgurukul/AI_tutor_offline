// The release policy of tutor-release (#149). Runs on Node 24, no install needed:
//   node --test supabase/functions/tutor-release/index.test.ts
import assert from "node:assert/strict";
import { mock, test } from "node:test";
import {
  handle,
  type Release,
  restStore,
  rolloutBucket,
  sha256Hex,
  type Store,
} from "./index.ts";

// The function logs each offer and failure; keep the test output to the results.
mock.method(console, "log", () => {});
mock.method(console, "error", () => {});

const INSTALL = "a1b2c3d4e5f60718";

function release(version: string, extra: Partial<Release> = {}): Release {
  return {
    version,
    runtime_id: "rt-a",
    track: "prod",
    channel: "all",
    release_json: `{"version":"${version}","platform":"windows","variant":"online"}`,
    signature: "c2ln",
    url: `https://downloads.example.org/AITutor-app-${version}.zip`,
    rollout_percent: 100,
    paused: false,
    min_supported_version: null,
    ...extra,
  };
}

interface Fake {
  enabled?: boolean;
  byId?: Record<string, boolean>;
  byToken?: Record<string, boolean>;
  releases?: Release[];
}

function store(fake: Fake): Store {
  return {
    updatesEnabled: async () => fake.enabled ?? true,
    deviceSwitches: async (installId, tokenHash) => [
      ...(installId in (fake.byId ?? {}) ? [fake.byId![installId]] : []),
      ...(tokenHash && tokenHash in (fake.byToken ?? {}) ? [fake.byToken![tokenHash]] : []),
    ],
    releases: async () => fake.releases ?? [release("1.1.0")],
  };
}

function ask(query: Record<string, string> = {}, headers: Record<string, string> = {}): Request {
  const params = new URLSearchParams({
    install_id: INSTALL, version: "1.0.0", platform: "windows", variant: "online", ...query,
  });
  return new Request(`https://x.supabase.co/functions/v1/tutor-release?${params}`, { headers });
}

test("the newest release reaches the laptop as the contract's plain answer", async () => {
  const response = await handle(ask(), store({ releases: [release("1.1.0"), release("1.2.0")] }));
  assert.equal(response.status, 200);
  assert.match(response.headers.get("Content-Type") ?? "", /application\/json/);
  assert.deepEqual(await response.json(), {
    manifest_contract: 1,
    release_json: release("1.2.0").release_json,
    signature: "c2ln",
    url: "https://downloads.example.org/AITutor-app-1.2.0.zip",
  });
});

test("updates are off for every laptop until someone turns them on", async () => {
  assert.equal((await handle(ask(), store({ enabled: false }))).status, 204);
});

test("a laptop's own switch stops it, found by install ID or by token", async () => {
  assert.equal((await handle(ask(), store({ byId: { [INSTALL]: false } }))).status, 204);
  const hash = await sha256Hex("token-1");
  const byToken = store({ byToken: { [hash]: false } });
  assert.equal((await handle(ask({}, { Authorization: "Bearer token-1" }), byToken)).status, 204);
  assert.equal((await handle(ask(), byToken)).status, 200); // no token: only the ID counts
  assert.equal((await handle(ask(), store({ byId: { [INSTALL]: true } }))).status, 200);
});

test("a paused release is skipped, and an older newer one is offered instead", async () => {
  const paused = store({ releases: [release("1.1.0", { paused: true })] });
  assert.equal((await handle(ask(), paused)).status, 204);
  const both = store({ releases: [release("1.1.0"), release("1.2.0", { paused: true })] });
  assert.equal((await (await handle(ask(), both)).json()).url,
    "https://downloads.example.org/AITutor-app-1.1.0.zip");
});

test("a laptop below min_supported_version is not offered that release", async () => {
  const fake = store({ releases: [release("1.3.0", { min_supported_version: "1.0.10" })] });
  assert.equal((await handle(ask({ version: "1.0.9" }), fake)).status, 204);
  assert.equal((await handle(ask({ version: "1.0.10" }), fake)).status, 200);
});

test("nothing newer by semver is no update: 1.0.10 is newer than 1.0.9", async () => {
  const fake = store({ releases: [release("1.0.9"), release("1.0.10")] });
  assert.equal((await handle(ask({ version: "1.0.10" }), fake)).status, 204);
  assert.equal((await (await handle(ask({ version: "1.0.9" }), fake)).json()).url,
    "https://downloads.example.org/AITutor-app-1.0.10.zip");
  assert.equal((await handle(ask(), store({ releases: [] }))).status, 204);
});

test("a release needing a runtime the laptop lacks is left out, so an older one still comes", async () => {
  const fake = store({ releases: [release("1.1.0"), release("1.2.0", { runtime_id: "rt-b" })] });
  const url = async (query: Record<string, string>) =>
    (await (await handle(ask(query), fake)).json()).url;
  assert.equal(await url({ runtimes: "rt-a" }), "https://downloads.example.org/AITutor-app-1.1.0.zip");
  assert.equal(await url({ runtimes: "rt-a,rt-b" }),
    "https://downloads.example.org/AITutor-app-1.2.0.zip");
  assert.equal(await url({}), "https://downloads.example.org/AITutor-app-1.2.0.zip"); // not said
  assert.equal(await url({ runtimes: "" }), "https://downloads.example.org/AITutor-app-1.2.0.zip");
  assert.equal((await handle(ask({ runtimes: "rt-c" }), fake)).status, 204);
});

test("versions the laptop rolled back (skip) are left out", async () => {
  const fake = store({ releases: [release("1.1.0"), release("1.2.0")] });
  assert.equal((await (await handle(ask({ skip: "1.2.0" }), fake)).json()).url,
    "https://downloads.example.org/AITutor-app-1.1.0.zip");
  assert.equal((await handle(ask({ skip: "1.1.0,1.2.0" }), fake)).status, 204);
});

test("only channel 'all' is served: a pilot row reaches nobody yet", async () => {
  const pilot = store({ releases: [release("1.2.0", { channel: "pilot" })] });
  assert.equal((await handle(ask(), pilot)).status, 204);
  const both = store({ releases: [release("1.1.0"), release("1.2.0", { channel: "pilot" })] });
  assert.equal((await (await handle(ask(), both)).json()).url,
    "https://downloads.example.org/AITutor-app-1.1.0.zip");
});

test("a laptop gets only its own track; no track is prod, as every older install", async () => {
  const fake = store({ releases: [release("1.1.0"), release("1.2.0", { track: "dev" })] });
  const url = async (query: Record<string, string>) =>
    (await (await handle(ask(query), fake)).json()).url;
  assert.equal(await url({}), "https://downloads.example.org/AITutor-app-1.1.0.zip");
  assert.equal(await url({ track: "prod" }), "https://downloads.example.org/AITutor-app-1.1.0.zip");
  assert.equal(await url({ track: "dev" }), "https://downloads.example.org/AITutor-app-1.2.0.zip");
  const devOnly = store({ releases: [release("1.2.0", { track: "dev" })] });
  assert.equal((await handle(ask(), devOnly)).status, 204); // a dev build never reaches prod
  assert.equal((await handle(ask({ track: "dev" }), store({ releases: [release("1.2.0")] }))).status,
    204);
  // A pilot row stays unserved on either track.
  const pilot = store({ releases: [release("1.2.0", { track: "dev", channel: "pilot" })] });
  assert.equal((await handle(ask({ track: "dev" }), pilot)).status, 204);
  assert.equal((await handle(ask({ track: "beta" }), fake)).status, 400);
});

test("the bucket is the contract's formula, as Python computes it", async () => {
  // int(hashlib.sha256(b"a1b2c3d4e5f60718:1.1.0").hexdigest()[:8], 16) % 100
  assert.equal(await rolloutBucket("a1b2c3d4e5f60718", "1.1.0"), 74);
  assert.equal(await rolloutBucket("laptop-0001", "2.0.3"), 30);
});

test("10% reaches about 10% of 1,000 laptops, tokenless ones too, and 50% keeps them", async () => {
  const ids = Array.from({ length: 1000 }, (_, i) => `laptop-${String(i).padStart(4, "0")}`);
  const reached = async (percent: number): Promise<Set<string>> => {
    const fake = store({ releases: [release("1.1.0", { rollout_percent: percent })] });
    const offered = new Set<string>();
    for (const id of ids) {
      if ((await handle(ask({ install_id: id }), fake)).status === 200) offered.add(id);
    }
    return offered;
  };
  const ten = await reached(10);
  assert.ok(ten.size >= 70 && ten.size <= 130, `10% reached ${ten.size} of 1000`);
  const fifty = await reached(50);
  assert.ok(fifty.size >= 430 && fifty.size <= 570, `50% reached ${fifty.size} of 1000`);
  assert.ok([...ten].every((id) => fifty.has(id)), "raising the rollout dropped a laptop");
  assert.equal((await reached(0)).size, 0);
  assert.equal((await reached(100)).size, 1000);
});

test("bad questions get 400, other methods 405, and a failed lookup 503", async () => {
  for (const query of [{ install_id: "short" }, { version: "1.0" }, { platform: "linux" },
    { variant: "full" }, { runtimes: "rt a" }, { runtimes: "rt-a," }, { skip: "1.0" },
    { skip: Array(51).fill("1.0.0").join(",") }]) {
    assert.equal((await handle(ask(query), store({}))).status, 400, JSON.stringify(query));
  }
  assert.equal((await handle(new Request(ask().url, { method: "POST" }), store({}))).status, 405);
  const broken: Store = { ...store({}), updatesEnabled: () => Promise.reject(new Error("down")) };
  assert.equal((await handle(ask(), broken)).status, 503);
});

test("restStore reads the switches and releases through PostgREST", async () => {
  const asked: string[] = [];
  const answers: Record<string, unknown> = {
    tutor_settings: [{ updates_enabled: true }],
    tutor_devices: [{ updates_enabled: true }],
    tutor_device_tokens: [{ tutor_devices: { updates_enabled: false } }],
    tutor_app_releases: [release("1.1.0")],
  };
  const fetcher = (async (url: string, init: RequestInit) => {
    asked.push(url);
    assert.equal((init.headers as Record<string, string>).apikey, "service-key");
    const table = new URL(url).pathname.split("/").pop()!;
    return Response.json(answers[table]);
  }) as typeof fetch;
  const rest = restStore("https://x.supabase.co", "service-key", fetcher);

  assert.equal(await rest.updatesEnabled(), true);
  assert.deepEqual(await rest.deviceSwitches(INSTALL, "abc"), [true, false]);
  assert.deepEqual(await rest.releases("windows", "lite"), [release("1.1.0")]);
  assert.ok(asked.some((url) => url.includes(`install_id=eq.${INSTALL}`)));
  assert.ok(asked.some((url) => url.includes("token_hash=eq.abc")));
  assert.ok(asked.some((url) => url.includes("platform=eq.windows&variant=eq.lite")));
  assert.ok(asked.some((url) => url.includes("select=version,runtime_id,track,channel,")));

  answers.tutor_settings = [];
  assert.equal(await rest.updatesEnabled(), false); // no settings row: off
  const failing = restStore("https://x", "k", (async () =>
    new Response("nope", { status: 500 })) as unknown as typeof fetch);
  await assert.rejects(failing.updatesEnabled(), /500/);
});

test("the paused or held-back newest release never falls back to a downgrade", async () => {
  for (const held of [{ paused: true }, { rollout_percent: 0 }]) {
    const fake = store({ releases: [release("1.0.0"), release("1.1.0"), release("1.2.0", held)] });
    assert.equal((await handle(ask({ version: "1.1.0" }), fake)).status, 204, JSON.stringify(held));
    assert.equal((await handle(ask({ version: "1.2.0" }), fake)).status, 204);
    assert.equal((await (await handle(ask(), fake)).json()).release_json,
      release("1.1.0").release_json);
  }
});

test("a pre-release is no version: never offered, and 400 when asked with", async () => {
  const fake = store({ releases: [release("1.0.10-rc"), release("1.0.9")] });
  assert.equal((await (await handle(ask(), fake)).json()).release_json,
    release("1.0.9").release_json);
  assert.equal((await handle(ask({ version: "1.0.10-rc" }), fake)).status, 400);
});

test("a question with a parameter missing gets 400 before anything is read", async () => {
  const unread: Store = { ...store({}), updatesEnabled: () => Promise.reject(new Error("read")) };
  for (const name of ["install_id", "version", "platform", "variant"]) {
    const url = new URL(ask().url);
    url.searchParams.delete(name);
    assert.equal((await handle(new Request(url), unread)).status, 400, name);
  }
});

test("each platform and variant asks for its own releases", async () => {
  const asked: string[] = [];
  const fake: Store = {
    ...store({}),
    releases: async (platform, variant) => {
      asked.push(`${platform}/${variant}`);
      return [];
    },
  };
  assert.equal((await handle(ask({ variant: "lite" }), fake)).status, 204);
  assert.equal((await handle(ask({ platform: "macos" }), fake)).status, 204);
  assert.deepEqual(asked, ["windows/lite", "macos/online"]);
});
