// Read-only release lookup. Release rows are populated only by the protected release publisher;
// the function returns their stored, detached signature without accepting client trust material.
import { createClient } from "jsr:@supabase/supabase-js@2";

const CONTRACT = "mitra-release-envelope/2";

function database() {
  return createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
    auth: { persistSession: false },
  });
}

function reply(status: number, body: unknown): Response {
  if (status === 204) {
    return new Response(null, { status, headers: { "Cache-Control": "no-store" } });
  }
  return Response.json(body, {
    status,
    headers: { "Cache-Control": "no-store", "Content-Type": "application/json" },
  });
}

Deno.serve(async (req) => {
  if (req.method !== "GET") return reply(405, { error: "GET only" });
  const query = new URL(req.url).searchParams;
  const platform = query.get("platform");
  const architecture = query.get("architecture");
  const variant = query.get("variant");
  const channel = query.get("channel");
  const installId = query.get("installation_id");
  const deviceInstallId = query.get("device_install_id") ?? installId;
  if (!(["windows", "macos"].includes(platform ?? "") &&
        ["x86_64", "arm64"].includes(architecture ?? "") &&
        ["online", "lite", "standard"].includes(variant ?? "") &&
        ["pilot", "all"].includes(channel ?? "") &&
        /^[0-9a-f-]{36}$/i.test(installId ?? "") &&
        /^[A-Za-z0-9_-]{8,64}$/.test(deviceInstallId ?? ""))) {
    return reply(400, { error: "invalid target or installation identity" });
  }
  if (platform === "windows" && architecture !== "x86_64") {
    return reply(400, { error: "unsupported Windows architecture" });
  }
  if ((platform === "windows" && variant === "standard") ||
      (platform === "macos" && variant !== "standard")) {
    return reply(400, { error: "variant does not match platform" });
  }

  const db = database();
  const { data: settings, error: settingsError } = await db
    .from("tutor_settings").select("updates_enabled").single();
  if (settingsError || !settings) {
    console.error("tutor-release: global update policy lookup failed", settingsError?.message);
    return reply(503, { error: "release policy unavailable" });
  }
  if (!settings.updates_enabled) return reply(204, null);

  const { data: device, error: deviceError } = await db
    .from("tutor_devices").select("updates_enabled").eq("install_id", deviceInstallId).maybeSingle();
  if (deviceError) {
    console.error("tutor-release: device update policy lookup failed", deviceError.message);
    return reply(503, { error: "release policy unavailable" });
  }
  // Tokenless installations may check releases. The random stable ID determines rollout locally;
  // device opt-out applies when an enrolled row exists and does not depend on the gateway token.
  if (device && !device.updates_enabled) return reply(204, null);

  const { data: release, error: releaseError } = await db
    .from("tutor_app_releases")
    .select("release_id, manifest_contract, version, platform, architecture, variant, channel, url, sha256, size_bytes, rollout_percent, paused, required, min_supported_version, notes, signing_key_id, envelope_signature")
    .eq("platform", platform).eq("architecture", architecture).eq("variant", variant)
    .eq("channel", channel).order("published_at", { ascending: false }).limit(1).maybeSingle();
  if (releaseError) {
    console.error("tutor-release: release lookup failed", releaseError.message);
    return reply(503, { error: "release lookup failed" });
  }
  if (!release) return reply(204, null);
  if (release.manifest_contract !== CONTRACT) {
    console.warn("tutor-release: ignoring unknown manifest contract", release.manifest_contract);
    return reply(204, null);
  }

  const envelope = {
    architecture: release.architecture,
    channel: release.channel,
    key_id: release.signing_key_id,
    manifest_contract: release.manifest_contract,
    min_supported_version: release.min_supported_version,
    notes: release.notes,
    paused: release.paused,
    platform: release.platform,
    release_id: release.release_id,
    required: release.required,
    rollout_percent: release.rollout_percent,
    schema_version: 2,
    sha256: release.sha256,
    size_bytes: release.size_bytes,
    url: release.url,
    variant: release.variant,
    version: release.version,
  };
  return reply(200, { envelope, signature: release.envelope_signature });
});
