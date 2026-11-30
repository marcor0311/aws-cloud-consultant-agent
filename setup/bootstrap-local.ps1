[CmdletBinding()]
param(
    [SecureString]$DatabasePassword
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot 'project\compose.delivery.yml'
$backend = Join-Path $repoRoot 'project\backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$projectEnv = Join-Path $repoRoot 'project\.env'
$projectEnvExample = Join-Path $repoRoot 'project\.env.example'
$privateDir = Join-Path $HOME '.config\aws-cloud-consultant-agent\dev'
$secretFile = Join-Path $privateDir 'secrets.env'
$dockerEnv = Join-Path $privateDir 'docker.env'

if (-not (Test-Path -LiteralPath $python)) {
    throw "Falta el entorno virtual del backend: $python"
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker no está disponible en PATH.'
}

New-Item -ItemType Directory -Force -Path $privateDir | Out-Null
if (-not (Test-Path -LiteralPath $projectEnv)) {
    Copy-Item -LiteralPath $projectEnvExample -Destination $projectEnv
}

if (-not $DatabasePassword) {
    $DatabasePassword = Read-Host 'Contraseña local de PostgreSQL' -AsSecureString
}
$credential = New-Object System.Management.Automation.PSCredential('delivery', $DatabasePassword)
$plainPassword = $credential.GetNetworkCredential().Password
if ([string]::IsNullOrWhiteSpace($plainPassword)) {
    throw 'La contraseña de PostgreSQL no puede estar vacía.'
}

function New-RandomBase64([int]$ByteCount) {
    $bytes = New-Object byte[] $ByteCount
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
    }
    finally {
        $generator.Dispose()
    }
    return [Convert]::ToBase64String($bytes)
}

function Read-EnvMap([string]$Path) {
    $values = [ordered]@{}
    if (Test-Path -LiteralPath $Path) {
        foreach ($line in Get-Content -LiteralPath $Path) {
            if ($line -match '^([A-Z0-9_]+)=(.*)$') {
                $values[$Matches[1]] = $Matches[2]
            }
        }
    }
    return $values
}

$escapedPassword = [Uri]::EscapeDataString($plainPassword)
$databaseUrl = "postgresql://delivery:$escapedPassword@127.0.0.1:55432/delivery"
$checkpointUrl = $databaseUrl
$values = Read-EnvMap $secretFile
$defaults = [ordered]@{
    WORKFLOW_ENABLED = '1'
    WORKFLOW_MODE = 'live'
    WORKFLOW_DATABASE_URL = $databaseUrl
    WORKFLOW_CHECKPOINT_URL = $checkpointUrl
    ARCHITECTURE_DATABASE_URL = $databaseUrl
    ARCHITECTURE_CHECKPOINT_URL = $checkpointUrl
    FINOPS_DATABASE_URL = $databaseUrl
    DELIVERY_DATABASE_URL = $databaseUrl
    WORKFLOW_MANAGER_ID = 'engagement-manager'
    ENGINEERING_OPERATOR = 'cloud-infrastructure-engineer'
    DELIVERY_ENGAGEMENT_MANAGER = 'engagement-manager'
    CALENDAR_ACCESS_CODE_SECRET = (New-RandomBase64 48)
    CALENDAR_ACCESS_SERVICE_KEY = (New-RandomBase64 48)
}

foreach ($entry in $defaults.GetEnumerator()) {
    if (-not $values.Contains($entry.Key)) {
        $values[$entry.Key] = $entry.Value
    }
}

$secretLines = foreach ($entry in $values.GetEnumerator()) {
    '{0}={1}' -f $entry.Key, $entry.Value
}
[IO.File]::WriteAllLines($secretFile, $secretLines, [Text.UTF8Encoding]::new($false))
[IO.File]::WriteAllLines(
    $dockerEnv,
    @("DELIVERY_POSTGRES_PASSWORD=$plainPassword"),
    [Text.UTF8Encoding]::new($false)
)

$env:DELIVERY_POSTGRES_PASSWORD = $plainPassword
try {
    & docker compose --env-file $dockerEnv -f $composeFile up -d --wait
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose no pudo iniciar PostgreSQL.' }

    Push-Location $backend
    try {
        & $python -c "from app.core.config import load_environment; load_environment(); from app.cli.delivery import main; import sys; sys.argv=['delivery','init-db']; main()"
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo inicializar el esquema de entrega.' }
    }
    finally {
        Pop-Location
    }
}
finally {
    Remove-Item Env:DELIVERY_POSTGRES_PASSWORD -ErrorAction SilentlyContinue
    $plainPassword = $null
}

Write-Host "Configuración privada: $secretFile"
Write-Host 'PostgreSQL está iniciado y el esquema de entrega fue comprobado.'
Write-Host 'Siguiente paso: .\setup\register-mcps.ps1'

