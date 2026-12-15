// Stores the online prompt of a release as a prod version, for GitHub Actions on a release tag
// (#79, supabase/README.md "Online prompt"). It never makes a version live, and it takes no
// prompt text: it copies a version already stored on dev whose text is the release's.
//
//   POST /tutor-prompt-publish
//   Authorization: Bearer <PROMPT_PUBLISH_SECRET>
//   {"set": "deepseek-v2", "contract": 1, "sha256": "<the release's templates/ text>",
//    "notes": "installer-0.4.0 (abc1234)"}
//
//   200 {"version": 9, "added": true, "from_dev_version": 7}   stored as prod v9, not live
//   200 {"version": 9, "added": false}                          prod's newest already holds it
//   409 the text was never published to dev: nobody tried it through the gateway
//
// So the secret, held only by GitHub Actions (a repository secret), can copy a dev version that
// someone with the service role key published into prod storage, and nothing else: it cannot
// write text of its own, make anything live, or read any other table. A release installer asks
// for the version it was built with (min_version), so it reaches students with that release.
//
// Only prod's newest version is reused. An older one with the same text is not: when the
// wording goes back to it (v1 A, v3 B live, then A again), an installer that asked for v1 would
// get v3, the wording just reverted (review of #100). The text is copied again instead.
//
// Any dev version with the text counts, live or not: a developer trying another change on dev
// at release time does not block the release, and their text cannot slip into it.
//
// One file with no local imports, so it can also be pasted into the dashboard's editor.

import { createClient, type SupabaseClient } from "jsr:@supabase/supabase-js@2";

const CONTENT_COLUMNS = "modules, parts, context, interactions, sha256";
const INSERT_TRIES = 3; // two runs at once can take the same next number: try the next one

function database(): SupabaseClient {
  return createClient(
    Deno.env.get("SUPABASE_URL")!,
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
    { auth: { persistSession: false } },
  );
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

interface PublishRequest {
  set: string;
  contract: number;
  sha256: string;
  notes: string;
}

function parse(body: unknown): PublishRequest | string {
  if (typeof body !== "object" || body === null) return "expected a JSON object";
  const { set, contract, sha256, notes } = body as Record<string, unknown>;
  if (typeof set !== "string" || !/^[a-z0-9][a-z0-9._-]{0,63}$/.test(set)) {
    return "set: expected a name";
  }
  if (typeof contract !== "number" || !Number.isInteger(contract) || contract < 1) {
    return "contract: expected a positive number";
  }
  if (typeof sha256 !== "string" || !/^[0-9a-f]{64}$/.test(sha256)) {
    return "sha256: expected 64 hex characters";
  }
  if (notes !== undefined && (typeof notes !== "string" || notes.length > 500)) {
    return "notes: expected text of at most 500 characters";
  }
  return { set, contract, sha256, notes: (notes as string | undefined) ?? "" };
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return errorReply(405, "POST only");

  const expected = Deno.env.get("PROMPT_PUBLISH_SECRET") ?? "";
  if (expected.length < 32) {
    console.error("tutor-prompt-publish: PROMPT_PUBLISH_SECRET is not set (32+ characters)");
    return errorReply(503, "publishing is not set up on this project");
  }
  const token = bearerToken(req);
  if (!token || !sameSecret(token, expected)) return errorReply(401, "secret refused");

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return errorReply(400, "expected a JSON body");
  }
  const asked = parse(body);
  if (typeof asked === "string") return errorReply(400, asked);
  const { set, contract, sha256, notes } = asked;
  const db = database();

  // Prod's newest version already holds it: the same release run again, or another release with
  // the same text. An older prod version with it does not count (see above).
  const { data: newestProd, error: prodError } = await db
    .from("tutor_prompt_versions")
    .select("version, sha256")
    .eq("template_set", set)
    .eq("contract", contract)
    .eq("channel", "prod")
    .order("version", { ascending: false })
    .limit(1)
    .maybeSingle<{ version: number; sha256: string }>();
  if (prodError) {
    console.error("tutor-prompt-publish: reading prod failed", prodError.message);
    return errorReply(503, "could not read the prompt versions");
  }
  if (newestProd?.sha256 === sha256) {
    return Response.json({ version: newestProd.version, added: false });
  }

  const { data: onDev, error: devError } = await db
    .from("tutor_prompt_versions")
    .select(`version, ${CONTENT_COLUMNS}`)
    .eq("template_set", set)
    .eq("contract", contract)
    .eq("channel", "dev")
    .eq("sha256", sha256)
    .order("version", { ascending: false })
    .limit(1)
    .maybeSingle<{ version: number; modules: string[]; parts: unknown; context: string;
      interactions: unknown; sha256: string }>();
  if (devError) {
    console.error("tutor-prompt-publish: reading dev failed", devError.message);
    return errorReply(503, "could not read the prompt versions");
  }
  if (!onDev) {
    return errorReply(
      409,
      `${set}: this release's prompt (sha ${sha256.slice(0, 12)}) was never published to dev, ` +
        "so nobody tried it through the gateway. From this commit run: uv run python -m " +
        `ai_tutor.tools.publish_prompt publish ${set} --notes "..." --activate, try it, then ` +
        "re-run this job.",
    );
  }

  for (let attempt = 1; attempt <= INSERT_TRIES; attempt++) {
    // One numbering for both channels, as publish_prompt keeps it.
    const { data: newest, error: maxError } = await db
      .from("tutor_prompt_versions")
      .select("version")
      .eq("template_set", set)
      .order("version", { ascending: false })
      .limit(1)
      .maybeSingle<{ version: number }>();
    if (maxError) {
      console.error("tutor-prompt-publish: reading the newest version failed", maxError.message);
      return errorReply(503, "could not read the prompt versions");
    }
    const version = (newest?.version ?? 0) + 1;
    const { error: insertError } = await db.from("tutor_prompt_versions").insert({
      template_set: set,
      version,
      contract,
      channel: "prod",
      modules: onDev.modules,
      parts: onDev.parts,
      context: onDev.context,
      interactions: onDev.interactions,
      sha256: onDev.sha256,
      // Which dev version it came from stays with it, beside the release's own notes.
      notes: notes ? `${notes}; from dev v${onDev.version}` : `from dev v${onDev.version}`,
    });
    if (!insertError) {
      return Response.json({ version, added: true, from_dev_version: onDev.version });
    }
    if (insertError.code !== "23505") { // anything but "that number was just taken"
      console.error("tutor-prompt-publish: storing failed", insertError.message);
      return errorReply(503, "could not store the version");
    }
  }
  return errorReply(503, "could not store the version: try again");
});
