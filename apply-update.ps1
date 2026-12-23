param([Parameter(Mandatory=$true)][string]$RequestFile, [switch]$ValidateOnly)
$ErrorActionPreference = 'Stop'
# A local transaction helper only: it never accesses the network, elevates, or kills processes.
function Assert-RegularPath([string]$Value) {
  $p = [IO.Path]::GetFullPath($Value)
  while ($p) {
    if (Test-Path -LiteralPath $p) {
      $item = Get-Item -LiteralPath $p -Force
      if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reparse points are not supported.' }
    }
    $parent = [IO.Path]::GetDirectoryName($p)
    if ($parent -eq $p) { break }; $p = $parent
  }
}
# Every independent onefile start (including rollback) needs a fresh extraction.
function Start-IndependentApp {
  $previous = $env:PYINSTALLER_RESET_ENVIRONMENT
  try {
    $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
    Start-Process @launch -PassThru
  } finally {
    if ($null -eq $previous) { Remove-Item Env:PYINSTALLER_RESET_ENVIRONMENT -ErrorAction SilentlyContinue }
    else { $env:PYINSTALLER_RESET_ENVIRONMENT = $previous }
  }
}
$changed = New-Object 'System.Collections.Generic.List[object]'
$success = $false
try {
  if ((Get-Item -LiteralPath $RequestFile).Length -gt 1048576) { throw 'Request too large.' }
  $r = Get-Content -LiteralPath $RequestFile -Raw | ConvertFrom-Json
  $stage = [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($RequestFile))
  [IO.File]::WriteAllText((Join-Path $stage 'active'), 'active')
  $target = [IO.Path]::GetFullPath($r.target)
  $root = [IO.Path]::GetDirectoryName($target)
  if (-not [IO.Path]::IsPathRooted($r.target) -or [IO.Path]::GetExtension($target) -ne '.exe') { throw 'Invalid target.' }
  if ($root.TrimEnd('\') -eq $stage.TrimEnd('\') -or $root.StartsWith($stage + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Target is inside staging.' }
  foreach ($p in @($target, $r.payload, $stage)) { Assert-RegularPath $p }
  if ([IO.Path]::GetFullPath($r.payload) -ne (Join-Path $stage ('payload.' + $r.format))) { throw 'Invalid staged payload.' }
  # Windows PowerShell/.NET Framework can expand an existing 8.3 parent while
  # normalizing RequestFile. Normalize both sides before exact filename pinning.
  foreach ($field in @('ready', 'proceed')) {
    if (-not [IO.Path]::IsPathRooted($r.$field)) { throw 'Invalid handshake.' }
    $canonical = [IO.Path]::GetFullPath($r.$field)
    $expected = [IO.Path]::GetFullPath((Join-Path $stage $field))
    if (-not [string]::Equals($canonical, $expected, [StringComparison]::OrdinalIgnoreCase)) { throw 'Invalid handshake.' }
    Assert-RegularPath $canonical
    $r.$field = $canonical
  }
  if ($r.size -lt 1 -or $r.size -gt 536870912 -or (Get-Item -LiteralPath $r.payload).Length -ne $r.size) { throw 'Invalid payload size.' }
  if ((Get-FileHash -LiteralPath $r.payload -Algorithm SHA256).Hash.ToLowerInvariant() -ne $r.sha256) { throw 'Invalid payload digest.' }
  if (-not [IO.Directory]::Exists($r.workingDirectory)) { throw 'Restart working directory missing.' }
  $launch = @{ FilePath=$target; WorkingDirectory=$r.workingDirectory }
  if ($r.restartArguments) { $launch.ArgumentList = [string]$r.restartArguments }
  $plan = New-Object 'System.Collections.Generic.List[object]'
  $unpack = Join-Path $stage 'unpacked'
  if ($r.format -eq 'exe') {
    $plan.Add(@{ source = $r.payload; destination = $target; relative = [IO.Path]::GetFileName($target) })
  } else { throw 'Only standalone EXE payloads are supported.' }
  # Refuse ACL failures before notifying the app to quit. Never elevate to bypass them.
  $probed = @{}
  foreach ($item in $plan) {
    $directory = [IO.Path]::GetDirectoryName($item.destination)
    while (-not (Test-Path -LiteralPath $directory)) { $directory = [IO.Path]::GetDirectoryName($directory) }
    if (-not $probed.ContainsKey($directory)) {
      $probe = Join-Path $directory ('.desktop-update-probe-' + [guid]::NewGuid())
      $handle = [IO.File]::Open($probe, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
      $handle.Dispose(); [IO.File]::Delete($probe); $probed[$directory] = $true
    }
  }
  if ($ValidateOnly) { Write-Output 'Portable payload preflight passed'; exit 0 }
  $backup = Join-Path $stage 'backup'
  # Snapshot only files in the package; unrelated files and userData never enter the replacement plan.
  foreach ($item in $plan) {
    if (Test-Path -LiteralPath $item.destination) {
      $saved = Join-Path $backup $item.relative
      [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($saved)) | Out-Null
      [IO.File]::Copy($item.destination, $saved, $false)
      $item.backup = $saved
    }
  }
  [IO.File]::WriteAllText($r.ready, 'ready')
  $limit = [DateTime]::UtcNow.AddSeconds(150)
  while (-not (Test-Path -LiteralPath $r.proceed)) {
    if (Test-Path (Join-Path $stage 'cancel')) { throw 'Update cancelled before authorization.' }
    if ([DateTime]::UtcNow -gt $limit) { throw 'Application did not authorize shutdown.' }; Start-Sleep -Milliseconds 100
  }
  if (Test-Path (Join-Path $stage 'cancel')) { throw 'Update cancelled before authorization.' }
  $parent = Get-Process -Id $r.parentPid -ErrorAction SilentlyContinue
  $limit = [DateTime]::UtcNow.AddSeconds(120)
  while ($parent -and -not $parent.HasExited) {
    if (Test-Path (Join-Path $stage 'cancel')) { throw 'Update authorization cancelled.' }
    if ([DateTime]::UtcNow -gt $limit) { throw 'Application remains open; replacement cancelled.' }
    Start-Sleep -Milliseconds 100
  }
  if (Test-Path (Join-Path $stage 'cancel')) { throw 'Update authorization cancelled.' }
  $parentExited = $true
  # A single-file portable launcher can outlive its extracted runtime briefly.
  # Wait for ordinary file handles to close instead of overwriting/killing it.
  foreach ($item in $plan) {
    if (Test-Path -LiteralPath $item.destination) {
      $limit = [DateTime]::UtcNow.AddSeconds(60)
      while ($true) {
        try {
          $handle = [IO.File]::Open($item.destination, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
          $handle.Dispose(); break
        } catch {
          if ([DateTime]::UtcNow -gt $limit) { throw 'Application files remain in use; replacement cancelled.' }
          Start-Sleep -Milliseconds 200
        }
      }
    }
  }
  foreach ($item in $plan) {
    Assert-RegularPath $item.destination
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($item.destination)) | Out-Null
    $changed.Add($item)
    [IO.File]::Copy($item.source, $item.destination, $true)
  }
  $readyFile = Join-Path $stage 'startup-ready'
  $env:DESKTOP_UPDATE_READY_FILE = $readyFile
  $new = Start-IndependentApp
  Remove-Item Env:DESKTOP_UPDATE_READY_FILE
  $limit = [DateTime]::UtcNow.AddSeconds(60)
  while (-not (Test-Path -LiteralPath $readyFile)) {
    if ($new.HasExited -or [DateTime]::UtcNow -gt $limit) { throw 'Updated application did not report ready.' }; Start-Sleep -Milliseconds 200
  }
  $success = $true
  [IO.File]::WriteAllText((Join-Path $stage 'result.txt'), 'Installed and restarted at original path; transaction payload and backup cleanup follows.')
} catch {
  $failure = $_.Exception.Message
  Remove-Item Env:DESKTOP_UPDATE_READY_FILE -ErrorAction SilentlyContinue
  if ($changed.Count -gt 0) {
    if ($new -and -not $new.HasExited) {
      $null = $new.CloseMainWindow()
      if (-not $new.WaitForExit(30000)) {
        [IO.File]::WriteAllText((Join-Path $stage 'result.txt'), ('Rollback deferred: application remains open. Backup: ' + $backup + '. ' + $failure))
        exit 1
      }
    }
    for ($i = $changed.Count - 1; $i -ge 0; $i--) {
      $item = $changed[$i]
      if ($item.backup) { [IO.File]::Copy($item.backup, $item.destination, $true) }
      elseif (Test-Path -LiteralPath $item.destination) { [IO.File]::Delete($item.destination) }
    }
    Start-IndependentApp | Out-Null
  }
  if ($parentExited -and $changed.Count -eq 0) { Start-IndependentApp | Out-Null }
  if ($stage) { [IO.File]::WriteAllText((Join-Path $stage 'result.txt'), $failure) }
  Write-Error $failure
  exit 1
}
finally {
  if ($stage) { Remove-Item -LiteralPath (Join-Path $stage 'active') -ErrorAction SilentlyContinue }
  if ($success) { Remove-Item -LiteralPath $r.payload,(Join-Path $stage 'unpacked'),(Join-Path $stage 'backup') -Recurse -Force -ErrorAction SilentlyContinue }
}
