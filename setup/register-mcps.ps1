[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $repoRoot 'project\backend'
$backendPython = Join-Path $backend '.venv\Scripts\python.exe'
$calendarRoot = Join-Path $repoRoot 'project\agents\1. calendar assistant'
$calendarPython = Join-Path $calendarRoot '.venv\Scripts\python.exe'
$directionScript = Join-Path $repoRoot 'project\agents\2. meeting assistant\src\agent.py'

foreach ($required in @($backendPython, $calendarPython, $directionScript)) {
    if (-not (Test-Path -LiteralPath $required)) { throw "Falta: $required" }
}
if (-not (Get-Command codex -ErrorAction SilentlyContinue)) {
    throw 'El comando codex no está disponible en PATH.'
}

function Reset-Mcp([string]$Name, [string[]]$Arguments) {
    & codex mcp remove $Name 2>$null
    & codex mcp add $Name @Arguments
    if ($LASTEXITCODE -ne 0) { throw "No se pudo registrar el MCP $Name" }
}

$backendEnv = @('--env', "PYTHONPATH=$backend", '--')
$calendarEnv = @('--env', "PYTHONPATH=$calendarRoot", '--')

Reset-Mcp 'workflow_control' ($backendEnv + @($backendPython, '-m', 'app.mcp_server'))
Reset-Mcp 'executive_direction' ($backendEnv + @($backendPython, $directionScript, 'mcp'))
Reset-Mcp 'aws_architecture' ($backendEnv + @(
    $backendPython, '-c',
    'from app.core.config import load_environment; load_environment(); from app.architecture.mcp_server import main; main()'
))
Reset-Mcp 'aws_finops' ($backendEnv + @(
    $backendPython, '-c',
    'from app.core.config import load_environment; load_environment(); from app.finops.mcp_server import main; main()'
))
Reset-Mcp 'aws_engineering' ($backendEnv + @($backendPython, '-m', 'app.delivery.engineering_mcp'))
Reset-Mcp 'project_closure' ($backendEnv + @($backendPython, '-m', 'app.delivery.mcp'))
Reset-Mcp 'engagement_calendar' ($calendarEnv + @($calendarPython, '-m', 'src.tools.calendar_mcp'))

Write-Host 'Siete servidores MCP registrados:'
& codex mcp list
Write-Host 'Reinicie Codex Desktop para cargar la configuración actualizada.'

