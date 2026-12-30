<#
.SYNOPSIS
  Builds MITRA's Windows installer and signed update package on this laptop, as the Installers
  workflow does on GitHub, with the updater pointed at the local feed (local_feed.py) (#149).

.DESCRIPTION
  1. A local Ed25519 key pair, made once in %USERPROFILE%\.mitra-local\release-key.json
     (never in the repository; a test key, not the team's release key).
  2. Optionally sets the version in backend\pyproject.toml (-Version).
  3. Builds the payload (build\payload) and the app package (build\release), with the public key
     in app-<version>\config\release_key.json.
  4. Signs release-online.json and release-lite.json with the private key.
  5. Copies the package to build\local-releases\<version>\, where local_feed.py offers it.
  6. Compiles the online installer into build\local-releases\<version>\installer\, with
     update_endpoint = http://127.0.0.1:<Port>/tutor-release (skip with -NoInstaller).

.EXAMPLE
  # The version you install first:
  powershell -ExecutionPolicy Bypass -File packaging\installer\local\build-local.ps1 -Version 1.0.1
  # After a UI change, the version the installed app should update itself to:
  powershell -ExecutionPolicy Bypass -File packaging\installer\local\build-local.ps1 -Version 1.0.2 -Quick -NoInstaller
#>
param(
  [string]$Version,
  [int]$Port = 8765,
  # The release feed the installed app asks: the local feed by default, or Supabase's
  # https://<ref>.supabase.co/functions/v1/tutor-release
  [string]$Endpoint,
  [ValidateSet("dev", "prod")][string]$Channel = "dev",  # update_channel: which rows it follows
  [switch]$Quick,        # reuse build\payload's Python, VC runtime, Ollama and library
  [switch]$NoInstaller   # only the update package (what an update downloads)
)
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path "$PSScriptRoot\..\..\..").Path
Set-Location $repo

function Step($text) { Write-Host "`n=== $text" -ForegroundColor Cyan }
function Run([string]$exe, [string[]]$arguments) {
  & $exe @arguments
  if ($LASTEXITCODE -ne 0) { throw "$exe failed with exit code $LASTEXITCODE" }
}

# 1. The local test key pair
Step "Local signing key"
$keyFile = "$env:USERPROFILE\.mitra-local\release-key.json"
if (-not (Test-Path $keyFile)) {
  $out = & uv run --project backend --frozen --with cryptography python backend/tools/payload/release_key.py new
  if ($LASTEXITCODE -ne 0) { throw "release_key.py new failed" }
  $halves = @($out | Where-Object { $_ -match '^\s{2}\S' } | ForEach-Object { $_.Trim() })
  if ($halves.Count -ne 2) { throw "release_key.py new printed something unexpected" }
  New-Item -ItemType Directory -Force (Split-Path $keyFile) | Out-Null
  $json = @{ private = $halves[0]; public = $halves[1] } | ConvertTo-Json
  [IO.File]::WriteAllText($keyFile, $json, (New-Object Text.UTF8Encoding $false))
  Write-Host "Made a new test key pair in $keyFile"
} else {
  Write-Host "Using $keyFile"
}
$key = Get-Content $keyFile -Raw | ConvertFrom-Json

# 2. The version
$pyproject = "$repo\backend\pyproject.toml"
if ($Version) {
  if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "-Version must look like 1.0.2" }
  $text = [IO.File]::ReadAllText($pyproject)
  $text = [regex]::Replace($text, '(?m)^version = "[^"]*"', "version = `"$Version`"", 1)
  [IO.File]::WriteAllText($pyproject, $text, (New-Object Text.UTF8Encoding $false))
}
$Version = ([regex]::Match([IO.File]::ReadAllText($pyproject), '(?m)^version = "([^"]*)"')).Groups[1].Value
Step "Building MITRA $Version"

# 3. Payload and app package
$env:AITUTOR_RELEASE_PUBLIC_KEY = $key.public
$env:AITUTOR_MIN_SUPPORTED_VERSION = "1.0.0"
$buildArgs = @("backend\tools\payload\build_payload.py", "--out", "build\payload", "--release-dir", "build\release")
# Without Visual Studio, the CRT step uses a saved redistributable folder (build\crt\VC\Redist\
# MSVC\<version>\x64\Microsoft.VC14x.CRT), as Visual Studio lays it out.
$crt = Get-ChildItem "build\crt\VC\Redist\MSVC\*\x64\Microsoft.VC14*.CRT" -Directory -ErrorAction SilentlyContinue |
  Sort-Object FullName | Select-Object -Last 1
if ($crt) { $buildArgs += @("--crt-dir", $crt.FullName); Write-Host "Visual C++ runtime from $($crt.FullName)" }
if ($Quick) {
  if (-not (Test-Path "build\payload\python\python.exe")) { throw "-Quick needs an earlier full build in build\payload" }
  $buildArgs += @("--skip", "python", "crt", "ollama", "library")
}
# Through uv: "python" on PATH is often only the Microsoft Store placeholder.
Run "uv" (@("run", "--no-project", "--python", "3.12", "python") + $buildArgs)

# 4. Sign
Step "Signing the update package"
$env:AITUTOR_RELEASE_SIGNING_KEY = $key.private
try {
  Run "uv" @("run", "--project", "backend", "--frozen", "--with", "cryptography", "python",
             "backend/tools/payload/release_key.py", "sign",
             "build/release/release-online.json", "build/release/release-lite.json")
} finally {
  Remove-Item Env:AITUTOR_RELEASE_SIGNING_KEY -ErrorAction SilentlyContinue
}

# 5. Where the local feed finds it
$dest = "$repo\build\local-releases\$Version"
if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
New-Item -ItemType Directory -Force $dest | Out-Null
Copy-Item build\release\* $dest
Write-Host "Update package for $Version is in $dest"

# 6. The installer
if (-not $NoInstaller) {
  Step "Compiling the installer"
  $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
  if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) was not found" }
  $current = (Get-Content build\payload\current.json -Raw | ConvertFrom-Json).current
  $build = Get-Content "build\payload\$($current.app)\config\build.json" -Raw | ConvertFrom-Json
  $model, $tag = $build.chat_model.Split(":")
  Run $iscc @("/DPayload=$repo\build\payload", "/DAppVersion=$($build.app_version)",
              "/DBuildId=$($build.commit)", "/DChatModelName=$model", "/DChatModelTag=$tag",
              "/DPayloadMB=$($build.payload_mb)", "/DOutputDir=$dest\installer",
              "/DLlmGateway=$env:AITUTOR_LLM_GATEWAY",
              "/DUpdateEndpoint=$(if ($Endpoint) { $Endpoint } else { "http://127.0.0.1:$Port/tutor-release" })",
              "/DUpdateChannel=$Channel",
              "$repo\packaging\installer\AITutor.iss")
  Get-ChildItem "$dest\installer\*.exe" | ForEach-Object { Write-Host "Installer: $($_.FullName)" -ForegroundColor Green }
}

Step "Done: MITRA $Version"
Get-ChildItem $dest -File | ForEach-Object { "{0,-55} {1,8:N1} MB" -f $_.Name, ($_.Length / 1MB) }
