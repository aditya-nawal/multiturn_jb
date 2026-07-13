param(
    [string]$ProjectRoot = "C:\Users\Admin\OneDrive - National University of Singapore\Paper_2_Retrieval_admission",
    [int]$MinSizeMb = 500
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $ProjectRoot)) {
    throw "Project root not found: $ProjectRoot"
}

function Get-FreeGb {
    $c = Get-PSDrive -Name C
    return [math]::Round($c.Free / 1GB, 2)
}

Write-Host "=== OneDrive Space Recovery ===" -ForegroundColor Cyan
Write-Host "Project root : $ProjectRoot"
Write-Host "Threshold    : $MinSizeMb MB"
Write-Host "C free (before): $(Get-FreeGb) GB"

# Target large model/state artifacts only. Do not touch .git or source files.
$patterns = @(
    "hidden_states_*.pt",
    "*.safetensors",
    "*.bin"
)

$minBytes = $MinSizeMb * 1MB
$targets = @()
foreach ($pat in $patterns) {
    $hits = Get-ChildItem $ProjectRoot -Recurse -File -Filter $pat -ErrorAction SilentlyContinue |
        Where-Object { $_.Length -ge $minBytes }
    $targets += $hits
}

$targets = $targets | Sort-Object FullName -Unique

if (-not $targets -or $targets.Count -eq 0) {
    Write-Host "No large artifact files found for online-only conversion." -ForegroundColor Yellow
    Write-Host "C free (after): $(Get-FreeGb) GB"
    exit 0
}

Write-Host "Converting $($targets.Count) files to online-only..." -ForegroundColor Yellow
foreach ($f in $targets) {
    & attrib +U -P "$($f.FullName)" | Out-Null
}

Write-Host "C free (after): $(Get-FreeGb) GB"
Write-Host "Done. OneDrive may continue reclaiming space for a few minutes." -ForegroundColor Green
