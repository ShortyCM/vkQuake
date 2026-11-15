param(
    [string]$SteamAudioSource = $env:STEAMAUDIO_SOURCE,
    [string]$Python = 'python',
    [string]$MSBuild = 'msbuild',
    [string]$NSIS = 'C:\Program Files (x86)\NSIS\makensis.exe'
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
if (!$SteamAudioSource) { $SteamAudioSource = Join-Path $repo 'build/steam-audio-upstream' }
if (!(Test-Path -LiteralPath (Join-Path $SteamAudioSource 'core/src/core/phonon.h'))) {
    throw 'Pass -SteamAudioSource pointing to your separate Steam Audio checkout.'
}
$runtimeSDK = Join-Path $repo 'build/release-dependencies/sdk'
if (!(Test-Path -LiteralPath (Join-Path $runtimeSDK 'REVISIONS.json'))) {
    throw 'Build the pinned runtime SDK with Misc/build-windows-dependencies.py first.'
}
$versionHeader = Get-Content -LiteralPath (Join-Path $repo 'Quake/quakever.h') -Raw
$major = [regex]::Match($versionHeader, '#define\s+VKQUAKE_VERSION_MAJOR\s+([0-9]+)').Groups[1].Value
$minor = [regex]::Match($versionHeader, '#define\s+VKQUAKE_VERSION_MINOR\s+([0-9]+)').Groups[1].Value
$patch = [regex]::Match($versionHeader, '#define\s+VKQUAKE_VER_PATCH\s+([0-9]+)').Groups[1].Value
$suffix = [regex]::Match($versionHeader, '#define\s+VKQUAKE_VER_SUFFIX\s+"([^"]*)"').Groups[1].Value
$version = "$major.$minor.$patch$suffix"
Push-Location $repo
try {
    & $MSBuild Windows/VisualStudio/vkquake.sln /p:Configuration=Release /p:Platform=x64 "/p:RuntimeSDK=$runtimeSDK" /m /nologo /v:minimal
    if ($LASTEXITCODE) { throw 'vkQuake build failed' }
    $archive = Join-Path $PSScriptRoot "vkQuake-${version}_windows_x64.zip"
    & $Python Misc/package-windows-release.py --steam-audio-source $SteamAudioSource --output $archive
    if ($LASTEXITCODE) { throw 'Source-paired package creation failed' }
    $payload = Join-Path $repo ('build/installer-' + [guid]::NewGuid().ToString('N'))
    Expand-Archive -LiteralPath $archive -DestinationPath $payload
    Set-Location $PSScriptRoot
    & $NSIS -V4 "-DSRCDIR=$payload" '-DPLATFORM=windows_x64' "-DVERSION=$version" vkQuake.nsi
    if ($LASTEXITCODE) { throw 'NSIS installer creation failed' }
} finally { Pop-Location }
