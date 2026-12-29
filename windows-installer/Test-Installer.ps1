[CmdletBinding()]
param()
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run installer acceptance on native Windows only.' }
$root = Split-Path $PSScriptRoot -Parent
$config = Get-Content (Join-Path $PSScriptRoot 'config.json') -Raw | ConvertFrom-Json
$metadata = Get-Content (Join-Path $root ($config.output + '/setup-windows.json')) -Raw | ConvertFrom-Json
$setup = Join-Path $root ($config.output + '/' + $metadata.assetUrl.Split('/')[-1])
$payload = Join-Path $root $config.payload
$expectedHash = (Get-FileHash -LiteralPath $payload -Algorithm SHA256).Hash
$ownedRoot = Join-Path (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Temp') ('toy-installer-fixture-' + [Guid]::NewGuid().ToString('N'))
$first = Join-Path $ownedRoot 'first install with spaces'
$second = Join-Path $ownedRoot 'second install with spaces'
$hive = if ($config.machineScope) { [Microsoft.Win32.RegistryHive]::LocalMachine } else { [Microsoft.Win32.RegistryHive]::CurrentUser }
$registry = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hive, [Microsoft.Win32.RegistryView]::Registry32)
$appKey = 'Software\leesh0829\' + $config.id
$desktop = [Environment]::GetFolderPath($(if ($config.machineScope) { 'CommonDesktopDirectory' } else { 'DesktopDirectory' }))
$programs = [Environment]::GetFolderPath($(if ($config.machineScope) { 'CommonPrograms' } else { 'Programs' }))
$desktopLink = Join-Path $desktop ($config.name + '.lnk')
$menuFolder = Join-Path $programs $config.name
if ((Test-Path -LiteralPath $desktopLink) -or (Test-Path -LiteralPath $menuFolder)) { throw 'Fixture refuses to overwrite existing user shortcuts.' }
$uninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\leesh0829.' + $config.id
if ($registry.OpenSubKey($appKey) -or $registry.OpenSubKey($uninstallKey)) { throw 'Fixture refuses to alter an existing installation registry entry.' }
function Invoke-Owned([string]$file, [string]$arguments) {
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $file; $info.Arguments = $arguments; $info.UseShellExecute = $false
    $process = [Diagnostics.Process]::Start($info)
    if (-not $process.WaitForExit(120000)) { throw 'Owned fixture installer exceeded its deadline; no unrelated process was terminated.' }
    if ($process.ExitCode -ne 0) { throw ('Installer exit code: ' + $process.ExitCode) }
    $process.Dispose()
}
function Assert-Installed([string]$directory) {
    $exe = Join-Path $directory $config.executable
    if (-not (Test-Path -LiteralPath $exe) -or (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $expectedHash) { throw 'Installer payload differs from the verified published runtime.' }
    $shell = New-Object -ComObject WScript.Shell
    foreach ($link in @($desktopLink,(Join-Path $menuFolder ($config.name + '.lnk')))) {
        $actual = if (Test-Path -LiteralPath $link) { $shell.CreateShortcut($link).TargetPath } else { '(missing shortcut)' }
        if ($actual -ne $exe) { throw ('Shortcut mismatch: ' + $link + '; expected=' + $exe + '; actual=' + $actual) }
    }
    $key = $registry.OpenSubKey($appKey)
    try { if (-not $key -or $key.GetValue('InstallLocation') -ne $directory) { throw 'Custom installation directory was not retained.' } } finally { if ($key) { $key.Dispose() } }
    $key = $registry.OpenSubKey($uninstallKey)
    try { if (-not $key -or $key.GetValue('DisplayVersion') -ne $metadata.version) { throw 'Installed Apps version does not match.' } } finally { if ($key) { $key.Dispose() } }
    if ([IO.File]::ReadAllText((Join-Path $directory 'Config\appsettings.json')) -ne '{"preserved":true}') { throw 'Existing configuration was overwritten.' }
    if (-not (Test-Path (Join-Path $directory 'user-sentinel.txt'))) { throw 'User data was removed.' }
}
function Uninstall-Owned([string]$directory) {
    Invoke-Owned (Join-Path $directory ('Uninstall-' + $config.id + '.exe')) '/S'
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    while ($true) {
        $key = $registry.OpenSubKey($appKey)
        try { $stillRegistered = $key -and $key.GetValue('InstallLocation') -eq $directory } finally { if ($key) { $key.Dispose() } }
        if (-not (Test-Path (Join-Path $directory $config.executable)) -and -not $stillRegistered) { break }
        if ([DateTime]::UtcNow -gt $deadline) { throw 'Uninstaller did not remove its owned application file.' }
        Start-Sleep -Milliseconds 100
    }
    if ([IO.File]::ReadAllText((Join-Path $directory 'Config\appsettings.json')) -ne '{"preserved":true}') { throw 'Existing configuration was overwritten.' }
    if (-not (Test-Path (Join-Path $directory 'user-sentinel.txt'))) { throw 'Uninstaller deleted user data.' }
}
try {
    New-Item -ItemType Directory -Path $first,$second -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $first 'Config'),(Join-Path $second 'Config') -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $first 'Config\appsettings.json'), '{"preserved":true}')
    [IO.File]::WriteAllText((Join-Path $second 'Config\appsettings.json'), '{"preserved":true}')
    [IO.File]::WriteAllText((Join-Path $first 'user-sentinel.txt'), 'Keep this user data')
    [IO.File]::WriteAllText((Join-Path $second 'user-sentinel.txt'), 'Keep this user data too')
    Invoke-Owned $setup ('/S /D=' + $first)
    Assert-Installed $first
    # Without /D, reinstall must reuse the cached custom directory, not nest folders.
    Invoke-Owned $setup '/S'
    Assert-Installed $first
    Invoke-Owned $setup ('/S /D=' + $second)
    Assert-Installed $second
    Uninstall-Owned $first
    Assert-Installed $second
    Uninstall-Owned $second
    if ($registry.OpenSubKey($appKey) -or $registry.OpenSubKey($uninstallKey)) { throw 'Uninstaller left installer-owned registry state.' }
    if ((Test-Path -LiteralPath $desktopLink) -or (Test-Path -LiteralPath $menuFolder)) { throw 'Uninstaller left installer-owned shortcuts.' }
    Write-Output 'PASS: real installer, custom paths, cached reinstall, relocation, safe uninstall and preserved user data.'
} finally {
    $registry.Dispose()
    # This directory was exclusively created for this test; it contains no user data.
    if (Test-Path -LiteralPath $ownedRoot) { Remove-Item -LiteralPath $ownedRoot -Recurse -Force }
}
