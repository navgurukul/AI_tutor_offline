param(
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [switch]$TestBuild
)

$ErrorActionPreference = "Stop"
if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) { throw "CMake is required." }
if (-not (Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    throw "MSVC cl.exe is unavailable. Enter the MSVC developer environment first."
}
if (-not $env:VCPKG_ROOT) { throw "VCPKG_ROOT is required to resolve the pinned native dependencies." }

$common = Join-Path $PSScriptRoot "..\common"
$manifest = $PSScriptRoot
$output = [System.IO.Path]::GetFullPath($OutputPath)
$destination = Split-Path -Parent $output
New-Item -ItemType Directory -Force -Path $destination | Out-Null
$buildType = if ($TestBuild) { "test" } else { "production" }
$build = Join-Path $env:RUNNER_TEMP "aitutor-native-$buildType"
$installRoot = Join-Path $PSScriptRoot "build"
$env:VCPKG_MANIFEST_DIR = $manifest

cmake -S $common -B $build `
    -DCMAKE_TOOLCHAIN_FILE="$env:VCPKG_ROOT\scripts\buildsystems\vcpkg.cmake" `
    -DVCPKG_TARGET_TRIPLET=x64-windows-static `
    -DVCPKG_MANIFEST_DIR="$manifest" `
    -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { throw "CMake configure failed: $LASTEXITCODE" }

$target = if ($TestBuild) { "aitutor_supervisor_tests" } else { "aitutor_supervisor" }
cmake --build $build --config Release --target $target
if ($LASTEXITCODE -ne 0) { throw "Native supervisor build failed: $LASTEXITCODE" }

$built = Join-Path $build "Release\$target.exe"
if (-not (Test-Path $built -PathType Leaf)) { throw "Expected native helper was not produced: $built" }
Copy-Item -Force $built $output
if ($TestBuild) {
    $pipeTests = Join-Path $build "Release\aitutor_overlapped_pipe_tests.exe"
    if (-not (Test-Path $pipeTests -PathType Leaf)) { throw "Overlapped pipe test executable was not produced: $pipeTests" }
    Copy-Item -Force $pipeTests (Join-Path $destination "aitutor_overlapped_pipe_tests.exe")
}
