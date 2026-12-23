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
# Stream the pinned payload through SHA-256 without optional cmdlet autoloading.
function Get-DesktopUpdateSha256([string]$Value) {
  $hash = $null
  $stream = $null
  try {
    $hash = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.FileStream]::new($Value, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    $digest = $hash.ComputeHash($stream)
    return [BitConverter]::ToString($digest).Replace('-', '').ToLowerInvariant()
  } finally {
    try { if ($stream) { $stream.Dispose() } }
    finally { if ($hash) { $hash.Dispose() } }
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
# Resolve an existing directory through its native handle, independently of any
# future handshake leaf. GetFullPath alone does not establish 8.3 alias identity.
function Get-CanonicalExistingDirectory([string]$Value) {
  $full = [IO.Path]::GetFullPath($Value)
  Assert-RegularPath $full
  if (-not [IO.Directory]::Exists($full)) { throw 'Handshake parent directory does not exist.' }
  if (-not ('DesktopUpdateDirectoryPaths' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;
public static class DesktopUpdateDirectoryPaths {
  [DllImport("kernel32.dll", EntryPoint = "CreateFileW", ExactSpelling = true, CharSet = CharSet.Unicode, SetLastError = true)]
  private static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
  [DllImport("kernel32.dll", EntryPoint = "GetFinalPathNameByHandleW", ExactSpelling = true, CharSet = CharSet.Unicode, SetLastError = true)]
  private static extern uint GetFinalPathNameByHandleW(SafeFileHandle handle, StringBuilder result, uint capacity, uint flags);
  public static string Resolve(string directory) {
    // Metadata only, share read/write/delete, OPEN_EXISTING, directory handle.
    using (SafeFileHandle handle = CreateFileW(directory, 0, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero)) {
      if (handle.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
      int capacity = 512;
      while (capacity <= 32768) {
        StringBuilder result = new StringBuilder(capacity);
        // FILE_NAME_NORMALIZED | VOLUME_NAME_DOS (both zero), never OPENED.
        uint length = GetFinalPathNameByHandleW(handle, result, (uint)capacity, 0);
        if (length == 0) throw new Win32Exception(Marshal.GetLastWin32Error());
        if (length < capacity) {
          string path = result.ToString();
          if (path.StartsWith(@"\\?\UNC\", StringComparison.OrdinalIgnoreCase)) return @"\\" + path.Substring(8);
          if (path.StartsWith(@"\\?\", StringComparison.Ordinal) && path.Length > 6 && path[5] == ':') return path.Substring(4);
          throw new IOException("Unsupported canonical directory namespace.");
        }
        if (length >= 32768) break;
        capacity = checked((int)length + 1);
      }
      throw new PathTooLongException("Canonical directory exceeds the supported bound.");
    }
  }
}
'@
  }
  $canonical = [DesktopUpdateDirectoryPaths]::Resolve($full)
  Assert-RegularPath $canonical
  return $canonical
}
function Get-PinnedHandshakePath([string]$Value, [string]$Field, [string]$CanonicalStage) {
  $parent = '<unresolved>'
  $canonicalParent = '<unresolved>'
  try {
    # Reject drive-relative/root-relative/device paths as well as unrooted paths.
    if (-not [IO.Path]::IsPathRooted($Value) -or $Value -notmatch '^(?:[A-Za-z]:[\\/]|\\\\(?![?.][\\/])[^\\/]+[\\/][^\\/]+[\\/])') { throw 'A fully rooted path is required.' }
    if ($Value -match '(^|[\\/])\.{1,2}([\\/]|$)') { throw 'Traversal components are not allowed.' }
    if (-not [string]::Equals([IO.Path]::GetFileName($Value), $Field, [StringComparison]::OrdinalIgnoreCase)) { throw 'The handshake leaf is not pinned.' }
    Assert-RegularPath $Value
    $full = [IO.Path]::GetFullPath($Value)
    $parent = [IO.Path]::GetDirectoryName($full)
    $canonicalParent = Get-CanonicalExistingDirectory $parent
    if (-not [string]::Equals($canonicalParent, $CanonicalStage, [StringComparison]::OrdinalIgnoreCase)) { throw 'The handshake parent is outside staging.' }
    $trusted = Join-Path $CanonicalStage $Field
    Assert-RegularPath $trusted
    return $trusted
  } catch {
    # Only path identities are diagnostic; never print the request or its tokens.
    throw "Invalid handshake: field=$Field input=$Value parent=$parent canonicalParent=$canonicalParent canonicalStage=$CanonicalStage; $($_.Exception.Message)"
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
  $canonicalStage = Get-CanonicalExistingDirectory $stage
  foreach ($field in @('ready', 'proceed')) {
    $r.$field = Get-PinnedHandshakePath $r.$field $field $canonicalStage
  }
  if ($r.size -lt 1 -or $r.size -gt 536870912 -or (Get-Item -LiteralPath $r.payload).Length -ne $r.size) { throw 'Invalid payload size.' }
  if ((Get-DesktopUpdateSha256 $r.payload) -ne $r.sha256) { throw 'Invalid payload digest.' }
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
