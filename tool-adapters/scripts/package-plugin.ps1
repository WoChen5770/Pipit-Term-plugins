param(
    [Parameter(Mandatory)][ValidateSet('xshell', 'putty', 'winscp', 'filezilla', 'xftp', 'securecrt')][string]$Tool,
    [Parameter(Mandatory)][string]$Version,
    [ValidateSet('x86_64', 'aarch64')][string]$Architecture = 'x86_64',
    [switch]$SkipBuild,
    [switch]$Offline
)

$ErrorActionPreference = 'Stop'
$semverPattern = '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(\.(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'
if ($Version.Length -gt 64 -or $Version -notmatch $semverPattern) {
    throw "Invalid plugin semantic version: $Version"
}
$pluginRepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$pluginManifest = Join-Path $pluginRepoRoot 'Cargo.toml'
$pluginTarget = if ($Architecture -eq 'aarch64') { 'aarch64-pc-windows-msvc' } else { 'x86_64-pc-windows-msvc' }
$pluginBinaryName = "pipit-$Tool"
$pluginTargetDir = Join-Path $pluginRepoRoot 'target'
$pluginBinary = Join-Path $pluginTargetDir "$pluginTarget\release\$pluginBinaryName.exe"
if (-not $SkipBuild) {
    $env:PIPIT_PLUGIN_VERSION = $Version
    $pluginCargoArgs = @('build', '--release', '--locked', '--manifest-path', $pluginManifest, '--target', $pluginTarget, '--target-dir', $pluginTargetDir, '--bin', $pluginBinaryName)
    if ($Offline -or $env:PIPIT_OFFLINE -eq '1') { $pluginCargoArgs += '--offline' }
    & cargo @pluginCargoArgs
    if ($LASTEXITCODE -ne 0) { throw "The independent launcher build failed with exit code $LASTEXITCODE." }
}
if (-not (Test-Path -LiteralPath $pluginBinary -PathType Leaf)) { throw "Launcher not found: $pluginBinary" }
if ($IsWindows -or $env:OS -eq 'Windows_NT') {
    $actualVersion = (Get-Item -LiteralPath $pluginBinary).VersionInfo.ProductVersion
    if ($actualVersion -ne $Version) {
        throw "Launcher version resource mismatch: expected '$Version', found '$actualVersion'. Rebuild with PIPIT_PLUGIN_VERSION=$Version."
    }
}
$pluginOutput = Join-Path $pluginRepoRoot "dist\plugins\pipit-$Tool-$Version-windows-$Architecture.pipit-plugin"
$pluginPythonArgs = @((Join-Path $PSScriptRoot 'package-plugin.py'), '--tool', $Tool, '--version', $Version, '--architecture', $Architecture, '--executable', $pluginBinary, '--output', $pluginOutput)
& python @pluginPythonArgs
if ($LASTEXITCODE -ne 0) { throw "The plugin packaging step failed with exit code $LASTEXITCODE." }
