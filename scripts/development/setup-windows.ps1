$ErrorActionPreference = "Stop"

$RootDir = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$RuntimeDir = Join-Path $RootDir "services\agent-runtime"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "Error: 'uv' is required. Install via 'winget install Astral-sh.uv'."
}

if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) {
    Write-Error "Error: 'pnpm' is required. Enable via 'corepack enable'."
}

Write-Host "Installing Node workspace packages..."
Push-Location $RootDir
pnpm install

Write-Host "Syncing Python 3.12+ environment in $RuntimeDir..."
Push-Location $RuntimeDir
uv python install 3.12
uv sync --python 3.12 --extra dev
Pop-Location
Pop-Location

Write-Host "Ivy Windows development environment initialized."
