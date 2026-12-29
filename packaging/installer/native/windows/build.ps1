param(
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [switch]$TestBuild
)

$ErrorActionPreference = "Stop"
if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) { throw "CMake is required." }
if (-not (Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    throw "MSVC cl.exe is unavailable. Enter the MSVC developer environment first."
}
if (-not (Get-Command MSBuild.exe -ErrorAction SilentlyContinue)) {
    throw "MSBuild.exe is unavailable. Enter the MSVC developer environment first."
}

$common = Join-Path $PSScriptRoot "..\common"
$output = [System.IO.Path]::GetFullPath($OutputPath)
$destination = Split-Path -Parent $output
New-Item -ItemType Directory -Force -Path $destination | Out-Null
$buildType = if ($TestBuild) { "test" } else { "production" }
$tempRoot = if ($env:RUNNER_TEMP) {
    $env:RUNNER_TEMP
} else {
    Join-Path $PSScriptRoot "..\..\..\..\build"
}
$build = Join-Path $tempRoot "aitutor-native-$buildType"

$releaseKeyId = ""
$releasePublicKeyHex = ""
if (-not $TestBuild) {
    $releaseKeyId = $env:AITUTOR_UPDATE_SIGNING_KEY_ID
    $releasePublicKeyB64 = $env:AITUTOR_UPDATE_SIGNING_PUBLIC_KEY_B64
    if ([string]::IsNullOrWhiteSpace($releaseKeyId) -xor [string]::IsNullOrWhiteSpace($releasePublicKeyB64)) {
        throw "Production release key ID and approved public key must be configured together."
    }
    if ($releaseKeyId) {
        if ($releaseKeyId -notmatch '^[a-z0-9._-]{1,64}$') { throw "Production release key ID is malformed." }
        try { $publicKeyBytes = [Convert]::FromBase64String($releasePublicKeyB64) }
        catch { throw "Production release public key is not valid Base64." }
        if ($publicKeyBytes.Length -ne 32) { throw "Production Ed25519 public key must be 32 bytes." }
        $releasePublicKeyHex = [Convert]::ToHexString($publicKeyBytes).ToLowerInvariant()
    }
}

cmake -G "NMake Makefiles" -S $common -B $build `
    -DCMAKE_BUILD_TYPE=Release `
    "-DAITUTOR_RELEASE_KEY_ID=$releaseKeyId" `
    "-DAITUTOR_RELEASE_PUBLIC_KEY_HEX=$releasePublicKeyHex"
if ($LASTEXITCODE -ne 0) { throw "CMake configure failed: $LASTEXITCODE" }

$target = if ($TestBuild) { "aitutor_supervisor_tests" } else { "aitutor_supervisor" }
cmake --build $build --config Release --target $target
if ($LASTEXITCODE -ne 0) { throw "Native supervisor build failed: $LASTEXITCODE" }

$built = Join-Path $build "$target.exe"
if (-not (Test-Path $built -PathType Leaf)) { $built = Join-Path $build "Release\$target.exe" }
if (-not (Test-Path $built -PathType Leaf)) { throw "Expected native helper was not produced: $built" }
Copy-Item -Force $built $output
if ($TestBuild) {
    $pipeTests = Join-Path $build "aitutor_overlapped_pipe_tests.exe"
    if (-not (Test-Path $pipeTests -PathType Leaf)) { $pipeTests = Join-Path $build "Release\aitutor_overlapped_pipe_tests.exe" }
    if (-not (Test-Path $pipeTests -PathType Leaf)) { throw "Overlapped pipe test executable was not produced: $pipeTests" }
    Copy-Item -Force $pipeTests (Join-Path $destination "aitutor_overlapped_pipe_tests.exe")
}
