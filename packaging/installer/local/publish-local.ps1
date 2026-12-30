<#
.SYNOPSIS
  Publishes a build from build-local.ps1 the way production will (#149): the update package goes
  where laptops download it, and one tutor_app_releases row per variant goes to Supabase with its
  address. The installed MITRA then finds it through Supabase's tutor-release, as in production.

.DESCRIPTION
  Reads build\local-releases\<version>\ (from build-local.ps1):
    AITutor-app-<version>-<commit>-windows.zip     what an installed MITRA downloads to update
    release-online.json(.sig), release-lite.json(.sig)
    installer\*.exe                                optional, for a fresh laptop

  Where the zip is downloaded from:
    (default)  this laptop: local_feed.py serves build\local-releases at
               http://127.0.0.1:<Port>/files/<version>/<zip>. Keep it running during the test.
               Needs migration 20261230120000_tutor_updates_local_urls.sql (allows that URL).
    -Repo      a GitHub release on that PUBLIC repo (gh release create), for a test that also
               covers the real download host.

  Then it checks the zip downloads without a login and upserts the rows through Supabase's REST
  API with the service role key, which is read from this window and never saved.

  Needs $env:SUPABASE_URL and $env:SUPABASE_SERVICE_ROLE_KEY (Supabase: Project Settings -> API),
  and updates on: update tutor_settings set updates_enabled = true;

.EXAMPLE
  $env:SUPABASE_URL = "https://<ref>.supabase.co"
  $env:SUPABASE_SERVICE_ROLE_KEY = "<service role key>"
  powershell -ExecutionPolicy Bypass -File packaging\installer\local\publish-local.ps1 -Version 1.0.2
#>
param(
  [string]$Version,
  [string]$Repo,
  [int]$Port = 8765,
  [string]$Tag,
  [ValidateRange(0, 100)][int]$Rollout = 100,
  [ValidateSet("dev", "prod")][string]$Channel = "dev",  # the laptops that get it (update_channel)
  [string]$Notes = "local test"
)
$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path "$PSScriptRoot\..\..\..").Path
Set-Location $repoRoot
function Step($text) { Write-Host "`n=== $text" -ForegroundColor Cyan }

if (-not $Version) {
  $Version = ([regex]::Match([IO.File]::ReadAllText("$repoRoot\backend\pyproject.toml"), '(?m)^version = "([^"]*)"')).Groups[1].Value
}
foreach ($name in "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY") {
  if (-not (Get-Item "Env:$name" -ErrorAction SilentlyContinue)) { throw "Set `$env:$name in this window first." }
}
$supabase = $env:SUPABASE_URL.TrimEnd("/")

$dir = "$repoRoot\build\local-releases\$Version"
$zip = Get-ChildItem "$dir\AITutor-app-*-windows.zip" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $zip) { throw "No update package in $dir. Run build-local.ps1 -Version $Version first." }
foreach ($variant in "online", "lite") {
  if (-not (Test-Path "$dir\release-$variant.json.sig")) { throw "release-$variant.json is not signed: run build-local.ps1 again." }
}

# 1. Where laptops download it
if ($Repo) {
  if (-not $Tag) { $Tag = "v$Version-test" }
  Step "GitHub release $Tag on $Repo"
  $visibility = & gh repo view $Repo --json visibility --jq .visibility
  if ($LASTEXITCODE -ne 0) { throw "gh cannot see $Repo" }
  if ($visibility -ne "PUBLIC") { throw "$Repo is ${visibility}; student laptops cannot download from it without a login." }
  $files = @($zip.FullName) + @(Get-ChildItem "$dir\installer\*.exe" -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
  $present = @(& gh release view $Tag --repo $Repo --json assets --jq '.assets[].name' 2>$null)
  if ($LASTEXITCODE -eq 0) {
    # The release exists (made by hand or by CI): add only what it lacks.
    $missing = @($files | Where-Object { $present -notcontains (Split-Path $_ -Leaf) })
    if ($missing.Count) { & gh release upload $Tag @missing --repo $Repo } else { Write-Host "The release already has every file." }
  } else {
    & gh release create $Tag @files --repo $Repo --prerelease --title "MITRA $Version (test)" --notes "$Notes"
  }
  if ($LASTEXITCODE -ne 0) { throw "gh release failed" }
  $url = "https://github.com/$Repo/releases/download/$Tag/$($zip.Name)"
} else {
  Step "Served from this laptop by local_feed.py"
  $url = "http://127.0.0.1:$Port/files/$Version/$($zip.Name)"
}

# 2. Downloadable without a login? (Follows GitHub's redirect to its CDN.)
Step "Checking the download"
try {
  $head = Invoke-WebRequest -Uri $url -Method Head -UseBasicParsing -MaximumRedirection 5
} catch {
  if (-not $Repo) { throw "Cannot reach $url. Start the file server first: uv run --no-project --python 3.12 python packaging\installer\local\local_feed.py" }
  throw
}
$length = [int64]$head.Headers["Content-Length"]
if ($head.StatusCode -ne 200 -or $length -ne $zip.Length) {
  throw "Download check failed: HTTP $($head.StatusCode), $length bytes (expected $($zip.Length))"
}
Write-Host "OK: $url ($([math]::Round($length / 1MB, 1)) MB)"

# 3. Supabase rows, one per variant (an existing row for this version is replaced)
Step "Supabase rows in tutor_app_releases"
$headers = @{
  apikey = $env:SUPABASE_SERVICE_ROLE_KEY
  Prefer = "resolution=merge-duplicates,return=representation"
}
# A new secret key (sb_secret_...) goes in apikey alone; a legacy service_role JWT also as Bearer.
if (-not $env:SUPABASE_SERVICE_ROLE_KEY.StartsWith("sb_")) {
  $headers.Authorization = "Bearer $env:SUPABASE_SERVICE_ROLE_KEY"
}
# Supabase refuses a secret key from anything that looks like a browser, and Windows
# PowerShell's default User-Agent starts with "Mozilla/5.0".
$agent = "mitra-publish-local/1.0"
foreach ($variant in "online", "lite") {
  $text = [IO.File]::ReadAllText("$dir\release-$variant.json")  # the exact bytes that were signed
  $release = $text | ConvertFrom-Json
  $row = [ordered]@{
    release_json = $text
    signature = ([IO.File]::ReadAllText("$dir\release-$variant.json.sig")).Trim()
    url = $url
    version = $release.version
    platform = $release.platform
    variant = $release.variant
    runtime_id = $release.runtime_id
    min_supported_version = $(if ($release.min_supported_version) { $release.min_supported_version } else { $null })
    channel = $Channel
    rollout_percent = $Rollout
    notes = $Notes
  }
  $body = [Text.Encoding]::UTF8.GetBytes(($row | ConvertTo-Json -Compress))
  try {
    $saved = Invoke-RestMethod -Method Post -Headers $headers -UserAgent $agent -ContentType "application/json; charset=utf-8" `
      -Uri "$supabase/rest/v1/tutor_app_releases?on_conflict=version,platform,variant,channel" -Body $body
  } catch {
    $detail = $_.ErrorDetails.Message
    if ($detail -match "url_check") { throw "Supabase refused the local URL: apply migration 20261230120000_tutor_updates_local_urls.sql first. $detail" }
    throw "Supabase refused the row: $detail"
  }
  Write-Host "$variant : $($saved[0].version) rollout $($saved[0].rollout_percent)% -> $($saved[0].url)"
}

Step "Published MITRA $Version"
Write-Host "An installed MITRA on an older version finds it at its next check: when it starts, then every 3 hours."
Write-Host "Clean up after the test (SQL Editor):"
Write-Host "  delete from tutor_app_releases where notes = '$Notes';"
Write-Host "  update tutor_settings set updates_enabled = false;"
if ($Repo) { Write-Host "  gh release delete $Tag --repo $Repo --cleanup-tag --yes" }
