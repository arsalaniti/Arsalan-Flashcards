param([switch]$SkipTests)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if ($env:OS -ne 'Windows_NT') { throw 'Build this installer on Windows x64.' }
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if (!(Test-Path $python)) {
  py -3.12 -m venv .venv
  if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 x64 is needed on the BUILD computer only.' }
}
& $python -m pip install --require-hashes -r requirements.lock
if ($LASTEXITCODE -ne 0) { throw 'Locked dependency installation failed.' }
& $python scripts\verify-assets.py
if ($LASTEXITCODE -ne 0) { throw 'Bundled resource verification failed.' }
& $python scripts\collect-licenses.py
if ($LASTEXITCODE -ne 0) { throw 'License collection failed.' }
if (!$SkipTests) {
  $env:QT_QPA_PLATFORM = 'offscreen'
  & $python -m pytest -q -m 'not integration' --junitxml=release\unit-tests.xml
  if ($LASTEXITCODE -ne 0) { throw 'Automated tests failed.' }
}
& $python -m PyInstaller --noconfirm --clean packaging\VocabCast.spec
if ($LASTEXITCODE -ne 0) { throw 'Application bundling failed.' }
$iscc = @(
  'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
  'C:\Program Files\Inno Setup 6\ISCC.exe'
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (!$iscc) { throw 'Install Inno Setup 6 on the BUILD computer. End users do not need it.' }
& $iscc packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
$installers = @(Get-ChildItem release -Filter '*Setup.exe')
if (!$installers.Count) { throw 'Compiler exited without producing an installer.' }
$checksums = foreach ($installer in $installers) {
  $stream = [System.IO.File]::OpenRead($installer.FullName)
  try {
    if ($stream.ReadByte() -ne 0x4D -or $stream.ReadByte() -ne 0x5A) {
      throw 'Installer does not have a Windows executable header.'
    }
  } finally { $stream.Dispose() }
  $digest = Get-FileHash $installer.FullName -Algorithm SHA256
  '{0}  {1}' -f $digest.Hash.ToLowerInvariant(), $installer.Name
}
$checksums | Set-Content release\SHA256SUMS.txt -Encoding Ascii
[ordered]@{
  target = 'Windows x64'
  application_version = '0.3.0'
  installer_compiled = $true
  unit_tests_run = !$SkipTests
  real_model_verification = 'Not run by build-windows.ps1; see acceptance reports from the optional verification jobs.'
  created_at_utc = [DateTime]::UtcNow.ToString('o')
} | ConvertTo-Json | Set-Content release\build-status.json -Encoding UTF8
Get-Content release\SHA256SUMS.txt

