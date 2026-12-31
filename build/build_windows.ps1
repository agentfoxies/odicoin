param([string]$Version = "dev")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
New-Item -ItemType Directory -Force -Path dist | Out-Null
py -m pip install -e ".[gui]" pyinstaller

foreach ($Mode in @("wallet","seed")) {
  $env:ODC_BUILD_MODE = $Mode
  $Name = if ($Mode -eq "seed") { "Odicoin-Seed" } else { "Odicoin-Wallet" }
  Remove-Item -Recurse -Force "build/pyi-$Mode","dist/$Name" -ErrorAction SilentlyContinue
  python -m PyInstaller --noconfirm --distpath dist --workpath "build/pyi-$Mode" build/odicoin.spec
  $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
  if (Test-Path $Iscc) {
    & $Iscc /DMyAppVersion=$Version /DMyAppName=$Name /DMySourceDir="..\dist\$Name" build\installer.iss
  } else {
    Write-Host "ISCC.exe not found; packaged folder is in dist\$Name"
  }
}
