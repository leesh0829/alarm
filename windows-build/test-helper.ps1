$ErrorActionPreference = 'Stop'
# Native-only transaction smoke tests. This file is never executed in WSL.
$stage = Join-Path $env:TEMP ('desktop-update-python-native-' + [guid]::NewGuid())
$root = Join-Path $env:TEMP ('desktop-update-target-' + [guid]::NewGuid())
New-Item -ItemType Directory $stage,$root | Out-Null
try {
  $source = 'using System; using System.IO; class App { static void Main(string[] args) { var p = Environment.GetEnvironmentVariable("DESKTOP_UPDATE_READY_FILE"); if (p != null) { File.WriteAllText(p, "ready"); File.WriteAllText(Path.Combine(Environment.CurrentDirectory, "args.txt"), string.Join("|", args)); } } }'
  $target = Join-Path $root 'App.exe'
  Add-Type -TypeDefinition $source -Language CSharp -OutputAssembly $target -OutputType ConsoleApplication
  $payload = Join-Path $stage 'payload.exe'
  Copy-Item -LiteralPath $target -Destination $payload
  $request = @{ target=$target;payload=$payload;parentPid=2147483647;format='exe';size=(Get-Item $payload).Length;sha256=(Get-FileHash $payload -Algorithm SHA256).Hash.ToLowerInvariant();ready=(Join-Path $stage 'ready');proceed=(Join-Path $stage 'proceed');applicationId='native.test';workingDirectory=$root;restartArguments='"--config" "config with spaces.json"' }
  $requestFile = Join-Path $stage 'request.json'
  $request | ConvertTo-Json | Set-Content $requestFile -Encoding UTF8
  $helper = Join-Path $PSScriptRoot '../apply-update.ps1'
  & powershell.exe -NoProfile -NonInteractive -File $helper -RequestFile $requestFile -ValidateOnly
  if ($LASTEXITCODE -ne 0) { throw 'Valid payload preflight failed' }
  # Exercise actual NTFS short/long aliases while both handshake leaves are absent.
  # Missing aliases are an environment failure, never a skipped regression.
  Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class PortablePathAliases {
  [DllImport("kernel32.dll", EntryPoint = "GetShortPathNameW", ExactSpelling = true, CharSet = CharSet.Unicode, SetLastError = true)]
  public static extern uint GetShortPathNameW(string path, StringBuilder result, uint size);
}
'@
  $longStage = [IO.Path]::GetFullPath($stage)
  $buffer = New-Object Text.StringBuilder 32768
  $length = [PortablePathAliases]::GetShortPathNameW($longStage, $buffer, $buffer.Capacity)
  if ($length -eq 0 -or $length -ge $buffer.Capacity) { throw 'Could not obtain native short path for handshake regression' }
  $shortStage = $buffer.ToString()
  if ([string]::Equals($shortStage, $longStage, [StringComparison]::OrdinalIgnoreCase)) { throw 'Native fixture needs an actual short/long alias pair' }
  Write-Output ('Handshake path fixture: raw=' + $stage + '; expanded=' + $longStage + '; short=' + $shortStage)
  function Assert-AbsentHandshakeLeaves {
    foreach ($leaf in @('ready', 'proceed')) {
      if (Test-Path -LiteralPath (Join-Path $stage $leaf)) { throw ('Preflight created or reused handshake leaf: ' + $leaf) }
    }
  }
  foreach ($useShortRequest in @($false, $true)) {
    Assert-AbsentHandshakeLeaves
    $requestPath = Join-Path $(if ($useShortRequest) { $shortStage } else { $longStage }) 'request.json'
    $request.ready = Join-Path $(if ($useShortRequest) { $longStage } else { $shortStage }) 'ready'
    $request.proceed = Join-Path $(if ($useShortRequest) { $shortStage } else { $longStage }) 'proceed'
    $request | ConvertTo-Json | Set-Content $requestPath -Encoding UTF8
    Write-Output ('Absent-leaf alias case: request=' + $requestPath + '; ready=' + $request.ready + '; proceed=' + $request.proceed)
    & powershell.exe -NoProfile -NonInteractive -File $helper -RequestFile $requestPath -ValidateOnly
    if ($LASTEXITCODE -ne 0) { throw 'Equivalent short/long handshake paths rejected' }
    Assert-AbsentHandshakeLeaves
  }
  function Assert-RejectedHandshake([string]$field, [string]$invalid) {
    $saved = $request[$field]
    try {
      $request[$field] = $invalid
      $request | ConvertTo-Json | Set-Content $requestFile -Encoding UTF8
      $ErrorActionPreference = 'Continue'
      & powershell.exe -NoProfile -NonInteractive -File $helper -RequestFile $requestFile -ValidateOnly 2>$null
      $ErrorActionPreference = 'Stop'
      if ($LASTEXITCODE -eq 0) { throw ('Unpinned handshake accepted: ' + $field + ' input=' + $invalid) }
    } finally { $request[$field] = $saved }
  }
  $foreignParent = Join-Path $stage 'foreign-parent'
  New-Item -ItemType Directory $foreignParent | Out-Null
  foreach ($field in @('ready', 'proceed')) {
    foreach ($invalid in @($field, ('C:' + $field), ('\' + $field), (Join-Path $root $field), (Join-Path $foreignParent $field), (Join-Path $stage ($field + '-foreign')), (Join-Path $stage ('..\outside\' + $field)), (Join-Path $stage ('foreign-parent\..\' + $field)))) {
      Assert-RejectedHandshake $field $invalid
      Assert-AbsentHandshakeLeaves
    }
  }
  # Junctions need no symlink privilege and exercise both an aliased parent and
  # an existing reparse leaf. Remove links non-recursively even on assertion failure.
  $junctionParent = Join-Path $stage 'junction-parent'
  New-Item -ItemType Junction -Path $junctionParent -Value $longStage | Out-Null
  try {
    foreach ($field in @('ready', 'proceed')) { Assert-RejectedHandshake $field (Join-Path $junctionParent $field) }
  } finally { [IO.Directory]::Delete($junctionParent) }
  foreach ($field in @('ready', 'proceed')) {
    $junctionLeaf = Join-Path $stage $field
    New-Item -ItemType Junction -Path $junctionLeaf -Value $root | Out-Null
    try { Assert-RejectedHandshake $field $junctionLeaf }
    finally { [IO.Directory]::Delete($junctionLeaf) }
  }
  Assert-AbsentHandshakeLeaves
  $request.ready = Join-Path $stage 'ready'
  $request.proceed = Join-Path $stage 'proceed'
  $request | ConvertTo-Json | Set-Content $requestFile -Encoding UTF8
  Write-Output 'Native handshake: absent mixed short/long aliases accepted; relative, foreign, traversal and reparse paths rejected'
  [IO.File]::WriteAllText((Join-Path $root 'settings.json'), 'user-data')
  Set-Content $request.proceed 'go'
  & powershell.exe -NoProfile -NonInteractive -File $helper -RequestFile $requestFile
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $stage 'startup-ready')) -or (Test-Path (Join-Path $stage 'backup/App.exe'))) { throw 'Path-preserving update failed' }
  if ((Get-Content (Join-Path $root 'settings.json') -Raw) -ne 'user-data' -or (Get-Content (Join-Path $root 'args.txt') -Raw) -ne '--config|config with spaces.json') { throw 'Data/arguments/CWD changed' }
  Remove-Item -LiteralPath (Join-Path $stage 'startup-ready')
  $originalHash = (Get-FileHash $target -Algorithm SHA256).Hash
  # A digest-valid file that cannot start must trigger rollback to the old executable.
  [IO.File]::WriteAllText($payload, 'not a Windows executable')
  $request.size = (Get-Item $payload).Length
  $request.sha256 = (Get-FileHash $payload -Algorithm SHA256).Hash.ToLowerInvariant()
  $request | ConvertTo-Json | Set-Content $requestFile -Encoding UTF8
  Remove-Item -LiteralPath (Join-Path $stage 'backup') -Recurse -Force -ErrorAction SilentlyContinue
  $ErrorActionPreference = 'Continue'
  & powershell.exe -NoProfile -NonInteractive -File $helper -RequestFile $requestFile 2>$null
  $ErrorActionPreference = 'Stop'
  if ($LASTEXITCODE -eq 0 -or (Get-FileHash $target -Algorithm SHA256).Hash -ne $originalHash) { throw 'Failed startup did not roll back' }
  $request.sha256 = '0' * 64
  $request | ConvertTo-Json | Set-Content $requestFile -Encoding UTF8
  $ErrorActionPreference = 'Continue'
  & powershell.exe -NoProfile -NonInteractive -File $helper -RequestFile $requestFile -ValidateOnly 2>$null
  $ErrorActionPreference = 'Stop'
  if ($LASTEXITCODE -eq 0) { throw 'Corrupt payload accepted' }
  # Cancellation must win even if a proceed marker has already been written.
  Copy-Item -LiteralPath $target -Destination $payload -Force
  $request.size = (Get-Item $payload).Length
  $request.sha256 = (Get-FileHash $payload -Algorithm SHA256).Hash.ToLowerInvariant()
  $request | ConvertTo-Json | Set-Content $requestFile -Encoding UTF8
  Remove-Item -LiteralPath (Join-Path $stage 'backup') -Recurse -Force -ErrorAction SilentlyContinue
  Set-Content (Join-Path $stage 'cancel') 'cancel'
  $ErrorActionPreference = 'Continue'
  & powershell.exe -NoProfile -NonInteractive -File $helper -RequestFile $requestFile 2>$null
  $ErrorActionPreference = 'Stop'
  if ($LASTEXITCODE -eq 0 -or (Get-FileHash $target -Algorithm SHA256).Hash -ne $originalHash) { throw 'Cancellation did not preserve original' }
  Write-Output 'EXE preflight, restart args/CWD, user data, ready handshake, cancellation, corruption and rollback passed'
} finally { Remove-Item -LiteralPath $stage,$root -Recurse -Force }
# Expected-negative child exits must not become this successful harness exit.
# Reached only after every assertion and the terminating-error cleanup succeeded.
exit 0
