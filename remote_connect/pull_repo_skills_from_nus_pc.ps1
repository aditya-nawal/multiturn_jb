param(
    [string]$HostAlias = "nus-pc",
    [string]$RemoteRoot = "C:/p2",
    [string]$ProjectRoot = "C:/Users/Admin/OneDrive - National University of Singapore/Paper_2_Retrieval_admission",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

function Write-Step {
    param([string]$Message)
    Write-Host $Message -ForegroundColor Cyan
}

$localCodexDir = Join-Path $ProjectRoot "codex"
$localSkillsDir = Join-Path $localCodexDir "skills"
$tempRoot = Join-Path $env:TEMP "paper2_codex_skills_pull"
$tempSkillsDir = Join-Path $tempRoot "skills"
$backupDir = "$localSkillsDir.backup-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$remoteSkills = "${HostAlias}:${RemoteRoot}/codex/skills"

Write-Step "Pulling repo skills from $remoteSkills"
Write-Host "Local project root: $ProjectRoot"
if ($DryRun) {
    Write-Host "[dry run] Would pull into $localSkillsDir" -ForegroundColor Yellow
    exit 0
}

New-Item -ItemType Directory -Path $localCodexDir -Force | Out-Null
if (Test-Path $tempRoot) {
    Remove-Item -LiteralPath $tempRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null

& scp -r $remoteSkills $tempRoot
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $tempSkillsDir)) {
    throw "Failed to pull repo skills from $remoteSkills"
}

if (Test-Path $localSkillsDir) {
    Write-Step "Backing up existing local skills to $backupDir"
    Move-Item -LiteralPath $localSkillsDir -Destination $backupDir
}

Write-Step "Installing pulled skills into $localSkillsDir"
Move-Item -LiteralPath $tempSkillsDir -Destination $localSkillsDir

if (Test-Path $tempRoot) {
    Remove-Item -LiteralPath $tempRoot -Recurse -Force
}

$skillCount = (Get-ChildItem -Path $localSkillsDir -Directory | Measure-Object).Count
Write-Host "Installed $skillCount skill folders." -ForegroundColor Green
if (Test-Path $backupDir) {
    Write-Host "Backup kept at: $backupDir" -ForegroundColor Yellow
}
