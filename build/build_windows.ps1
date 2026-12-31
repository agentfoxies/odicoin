param([string]$Version = "dev")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
New-Item -ItemType Directory -Force -Path dist | Out-Null
python -m pip install -e ".[gui]" pyinstaller
if ($LASTEXITCODE -ne 0) {
  throw "Dependency installation failed."
}

foreach ($Mode in @("wallet","seed")) {
  $env:ODC_BUILD_MODE = $Mode
  $Name = if ($Mode -eq "seed") { "Odicoin-Seed" } else { "Odicoin-Wallet" }
  Remove-Item -Recurse -Force "build/pyi-$Mode","dist/$Name" -ErrorAction SilentlyContinue
  python -m PyInstaller --noconfirm --distpath dist --workpath "build/pyi-$Mode" build/odicoin.spec
  if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed for $Mode."
  }
  $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
  if (Test-Path $Iscc) {
    & $Iscc /DMyAppVersion=$Version /DMyAppName=$Name /DMySourceDir="..\dist\$Name" build\installer.iss
    if ($LASTEXITCODE -ne 0) {
      throw "Inno Setup failed for $Mode."
    }
  } else {
    throw "Inno Setup compiler not found: $Iscc"
  }
}
