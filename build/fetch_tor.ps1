param(
  [string]$Version = "16.0.4",
  [string]$Arch = "windows-x86_64",
  [string]$OutDir = "build/cache/tor"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$bundle = "tor-expert-bundle-$Arch-$Version.tar.gz"
$url = "https://archive.torproject.org/tor-package-archive/torbrowser/$Version/$bundle"
$tmp = Join-Path $env:TEMP $bundle

Write-Host "Downloading $url"
Invoke-WebRequest -Uri $url -OutFile $tmp

$expected = $env:ODC_TOR_SHA256
if ($expected) {
  $actual = (Get-FileHash -Algorithm SHA256 $tmp).Hash.ToLower()
  if ($actual -ne $expected.ToLower()) {
    throw "SHA256 mismatch for $bundle. expected=$expected actual=$actual"
  }
  Write-Host "SHA256 verified: $actual"
} else {
  $actual = (Get-FileHash -Algorithm SHA256 $tmp).Hash.ToLower()
  Write-Host "WARNING: no ODC_TOR_SHA256 provided; downloaded SHA256=$actual"
  Write-Host "Verify this against official Tor Project release metadata before public release."
}

# Extract
$extract = Join-Path $env:TEMP "odicoin-tor-extract"
if (Test-Path $extract) { Remove-Item -Recurse -Force $extract }
New-Item -ItemType Directory -Force -Path $extract | Out-Null
tar -xzf $tmp -C $extract

$torExe = Join-Path $extract "tor/tor.exe"
if (!(Test-Path $torExe)) {
  throw "tor.exe not found in extracted bundle"
}

Copy-Item -Recurse -Force (Join-Path $extract "tor/*") $OutDir
Write-Host "Tor bundle extracted to $OutDir"
Get-ChildItem $OutDir | Select-Object Name,Length
