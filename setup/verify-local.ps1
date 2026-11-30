[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot 'project\compose.delivery.yml'
$privateDir = Join-Path $HOME '.config\aws-cloud-consultant-agent\dev'
$secretFile = Join-Path $privateDir 'secrets.env'
$dockerEnv = Join-Path $privateDir 'docker.env'
$backendPython = Join-Path $repoRoot 'project\backend\.venv\Scripts\python.exe'
$calendarPython = Join-Path $repoRoot 'project\agents\1. calendar assistant\.venv\Scripts\python.exe'

$failures = [System.Collections.Generic.List[string]]::new()
$warnings = [System.Collections.Generic.List[string]]::new()
function Test-Item([string]$Label, [bool]$Condition) {
    if ($Condition) { Write-Host "[OK] $Label" -ForegroundColor Green }
    else { Write-Host "[FALTA] $Label" -ForegroundColor Red; $failures.Add($Label) }
}
function Warn-Item([string]$Label, [bool]$Condition) {
    if ($Condition) { Write-Host "[OK] $Label" -ForegroundColor Green }
    else { Write-Host "[AVISO] $Label" -ForegroundColor Yellow; $warnings.Add($Label) }
}

$dockerAvailable = $null -ne (Get-Command docker -ErrorAction SilentlyContinue)
Warn-Item 'Docker CLI visible en esta terminal' $dockerAvailable
Test-Item 'Codex CLI' ($null -ne (Get-Command codex -ErrorAction SilentlyContinue))
Test-Item 'Python del backend' (Test-Path -LiteralPath $backendPython)
Test-Item 'Python del agente 1' (Test-Path -LiteralPath $calendarPython)
Test-Item 'secrets.env privado' (Test-Path -LiteralPath $secretFile)
Warn-Item 'docker.env privado para reinicios reproducibles' (Test-Path -LiteralPath $dockerEnv)

if ($dockerAvailable -and (Test-Path -LiteralPath $dockerEnv)) {
    & docker compose --env-file $dockerEnv -f $composeFile ps
    if ($LASTEXITCODE -ne 0) { $failures.Add('Docker Compose') }
}

if (Test-Path -LiteralPath $secretFile) {
    $requiredNames = @(
        'WORKFLOW_ENABLED', 'WORKFLOW_MODE', 'WORKFLOW_DATABASE_URL',
        'WORKFLOW_CHECKPOINT_URL', 'ARCHITECTURE_DATABASE_URL',
        'ARCHITECTURE_CHECKPOINT_URL', 'FINOPS_DATABASE_URL',
        'DELIVERY_DATABASE_URL', 'CALENDAR_ACCESS_CODE_SECRET',
        'CALENDAR_ACCESS_SERVICE_KEY'
    )
    $presentNames = Get-Content -LiteralPath $secretFile |
        Where-Object { $_ -match '^[A-Z0-9_]+=.+$' } |
        ForEach-Object { ($_ -split '=', 2)[0] }
    foreach ($name in $requiredNames) {
        Test-Item "Variable privada $name" ($name -in $presentNames)
    }
}

if (Get-Command codex -ErrorAction SilentlyContinue) {
    $inventory = (& codex mcp list 2>&1 | Out-String)
    foreach ($name in @(
        'workflow_control', 'engagement_calendar', 'executive_direction',
        'aws_architecture', 'aws_finops', 'aws_engineering', 'project_closure'
    )) {
        Test-Item "MCP $name" ($inventory -match [regex]::Escape($name))
    }
}

if ($failures.Count -gt 0) {
    Write-Error ('Verificación incompleta: ' + ($failures -join ', '))
}
if ($warnings.Count -gt 0) {
    Write-Warning ('Avisos no bloqueantes: ' + ($warnings -join ', '))
}
Write-Host 'Verificación local básica completada. La prueba final debe hacerse por protocolo MCP real desde Codex.'

