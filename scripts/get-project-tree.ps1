<#
.SYNOPSIS
    Writes a project directory tree to a Markdown/text file.
    The *contents* of noisy folders (node_modules, __pycache__, venv, .git, …)
    are skipped, but the folder names themselves are still listed.

.EXAMPLE
    scripts\get-project-tree.ps1
    scripts\get-project-tree.ps1 -RootPath C:\code\myproj -OutputFile tree.md
    scripts\get-project-tree.ps1 -DirsOnly                 # only directories
    scripts\get-project-tree.ps1 -MarkdownFence            # wrap output in ``` fences
    scripts\get-project-tree.ps1 -IgnoreEntirely @('.git', '.claude', '.github', '.pytest_cache', '.idea','.vscode', '__pycache__')
                                               # hide these folders completely
#>

[CmdletBinding()]
param(
    [string]$RootPath   = (Get-Location).Path,
    [string]$OutputFile = 'tree.md',
    [switch]$DirsOnly,
    [switch]$MarkdownFence,
    # Extra names (wildcards allowed) whose folder name AND contents are
    # both omitted. Added to $IgnoreEntirelyDirNames below.
    [string[]]$IgnoreEntirely = @()
)

# Folders whose CONTENTS are skipped. Their names are still emitted.
# Supports wildcards (e.g. '*.egg-info').
$IgnoreDirNames = @(
    # Node.js / JS tooling
    'node_modules', '.pnpm-store', 'bower_components',
    '.next', '.nuxt', '.svelte-kit', '.angular', '.parcel-cache',
    '.cache', '.turbo', 'dist', 'build', 'out', 'coverage',
    # Python
    '__pycache__', '.venv', 'venv', 'env', '.env', 'virtualenv',
    'site-packages', '.eggs', '*.egg-info',
    '.pytest_cache', '.mypy_cache', '.ruff_cache', '.tox', '.nox', 'htmlcov',
    # VCS / IDE
    '.git', '.hg', '.svn', '.idea', '.vscode', '.vs',
    # Other build artifacts
    '.gradle', 'target', '.terraform'
)

# Folders whose name AND contents are BOTH skipped (nothing is emitted).
# Empty by default; customize here or pass -IgnoreEntirely @('a','b').
$IgnoreEntirelyDirNames = @()
$IgnoreEntirelyDirNames += $IgnoreEntirely

function Test-IgnoredDirectoryName {
    param([string]$Name)
    foreach ($pattern in $IgnoreDirNames) {
        if ($Name -like $pattern) { return $true }
    }
    return $false
}

function Test-IgnoredEntirelyDirectoryName {
    param([string]$Name)
    foreach ($pattern in $IgnoreEntirelyDirNames) {
        if ($Name -like $pattern) { return $true }
    }
    return $false
}

function Get-TreeLines {
    param(
        [System.IO.DirectoryInfo]$Directory,
        [string]$Indent = ''
    )

    try {
        $children = @(
            Get-ChildItem -LiteralPath $Directory.FullName -Force -ErrorAction Stop |
                Where-Object { -not $DirsOnly.IsPresent -or $_.PSIsContainer } |
                # Drop folders that are ignored entirely (name + contents).
                Where-Object { -not ($_.PSIsContainer -and (Test-IgnoredEntirelyDirectoryName -Name $_.Name)) } |
                Sort-Object @{ Expression = { -not $_.PSIsContainer } },
                            @{ Expression = { $_.Name.ToLowerInvariant() } }
        )
    }
    catch {
        "$Indent+---<access denied>"
        return
    }

    for ($i = 0; $i -lt $children.Count; $i++) {
        $child  = $children[$i]
        $isLast = ($i -eq $children.Count - 1)

        # Always emit the name, even if the folder is on the ignore list.
        "$Indent+---$($child.Name)"

        # Recurse only into non-ignored folders.
        if ($child.PSIsContainer -and -not (Test-IgnoredDirectoryName -Name $child.Name)) {
            $nextIndent = $Indent + $(if ($isLast) { '    ' } else { '|   ' })
            Get-TreeLines -Directory $child -Indent $nextIndent
        }
    }
}

# ---------------------------------------------------------------------------

$rootItem  = Get-Item -LiteralPath (Resolve-Path -LiteralPath $RootPath).Path
Write-Host "Scanning: $($rootItem.FullName)"

$lines = @("$($rootItem.Name)/") + @(Get-TreeLines -Directory $rootItem)

if ($MarkdownFence) {
    $lines = @('```') + $lines + @('```')
}

$outPath = if ([System.IO.Path]::IsPathRooted($OutputFile)) {
    $OutputFile
} else {
    Join-Path (Get-Location).Path $OutputFile
}
$outPath = [System.IO.Path]::GetFullPath($outPath)

# UTF-8 without BOM — safe for both Windows PowerShell 5.1 and PowerShell 7+
[System.IO.File]::WriteAllLines(
    $outPath,
    [string[]]$lines,
    (New-Object System.Text.UTF8Encoding($false))
)

Write-Host "Tree written to: $outPath ($($lines.Count) lines)"