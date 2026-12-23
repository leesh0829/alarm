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
