<#
.SYNOPSIS
  Production/staging Windows build, sidecar staging, NSIS/MSI packaging, and Authenticode verification.
#>
param(
  [ValidateSet("staging", "production")]
  [string]$Environment = "production",
  [switch]$RequireSigned
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path "$PSScriptRoot\..\..").Path
Set-Location $RepoRoot

Write-Host "==> Verifying contracts parity"
python packages/contracts/scripts/generate_contracts.py --check
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "==> Building frozen Windows sidecar binary"
python scripts/build/build_sidecar.py --target x86_64-pc-windows-msvc
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$ConfigOverlay = if ($Environment -eq "staging") {
  "src-tauri/tauri.staging.conf.json"
} else {
  "src-tauri/tauri.bundle.conf.json"
}

Write-Host "==> Building Ivy Desktop ($Environment) via Tauri (NSIS + MSI)"
pnpm --filter @ivy/desktop tauri build --config $ConfigOverlay --bundles nsis,msi
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$BundleRoot = Join-Path $RepoRoot "apps\desktop\src-tauri\target\release\bundle"
$Artifacts = Get-ChildItem -Path $BundleRoot -Recurse -Include *.exe,*.msi | Where-Object { $_.FullName -match "\\(nsis|msi)\\" }
if (-not $Artifacts) {
  throw "No Windows installer artifacts (.exe / .msi) were produced under $BundleRoot"
}

$OutDir = Join-Path $RepoRoot "dist-release\windows"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

foreach ($Art in $Artifacts) {
  $Dest = Join-Path $OutDir $Art.Name
  Copy-Item -Force $Art.FullName $Dest
  if ($RequireSigned) {
    $Sig = Get-AuthenticodeSignature -FilePath $Dest
    if ($Sig.Status -ne "Valid") {
      throw "Authenticode signature check failed for $($Art.Name): status=$($Sig.Status)"
    }
  }
}

Get-ChildItem -Path $OutDir -File | ForEach-Object {
  $Hash = (Get-FileHash -Path $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
  "$Hash  $($_.Name)"
} | Set-Content -Path (Join-Path $OutDir "SHA256SUMS.txt") -Encoding utf8

Write-Host "==> Windows release artifacts written to $OutDir"
