param([ValidateRange(1024,65535)][int]$Port = 18701)

# Run only the five long-context cases against a temporary Agent (clarification limits 10/10).
# Uses the shared eval database: do not run another eval or reset fixtures concurrently.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$serviceDir = Join-Path $repoRoot 'agent-service'
$python = Join-Path $serviceDir '.venv\Scripts\python.exe'

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$reportDir = Join-Path $repoRoot 'eval\reports'
$report = Join-Path $reportDir "$stamp-longcontext-limits10.json"
$stdoutLog = Join-Path $reportDir "$stamp-longcontext-agent.stdout.log"
$stderrLog = Join-Path $reportDir "$stamp-longcontext-agent.stderr.log"
$keys = @('AGENT_MAX_CLARIFICATIONS', 'AGENT_MAX_TOTAL_CLARIFICATIONS', 'EVAL_AGENT_BASE')
$saved = @{}
foreach ($key in $keys) { $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
$agentProcess = $null
$evalExitCode = 1
if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
    throw "Port $port is already in use. No service was stopped."
}
New-Item -ItemType Directory -Path $reportDir -Force | Out-Null
Push-Location $repoRoot
try {
    $env:AGENT_MAX_CLARIFICATIONS = '10'
    $env:AGENT_MAX_TOTAL_CLARIFICATIONS = '10'
    $env:EVAL_AGENT_BASE = "http://127.0.0.1:$port/api/v1/agent"
    # Start-Process inherits these process-local settings; .env is not modified.
    $agentProcess = Start-Process -FilePath $python -ArgumentList @(
        '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$port"
    ) -WorkingDirectory $serviceDir -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $agentProcess.Refresh()
        if ($agentProcess.HasExited) { throw "Temporary Agent exited. See $stderrLog" }
        try {
            $health = Invoke-RestMethod "http://127.0.0.1:$port/health" -TimeoutSec 2
            $ready = $true
            break
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $ready) { throw "Temporary Agent did not become ready. See $stderrLog" }
    Write-Host 'Long-context eval: 5 cases x 1; clarification limits 10/10; real model calls enabled.'
    & $python eval/inspect_tasks/run.py `
        --dataset eval/datasets/dev/task_level_longcontext.yaml `
        --repeat 1 --judge-from-agent-config --out $report
    $evalExitCode = $LASTEXITCODE
    Write-Host "Report: $report"
} finally {
    if ($null -ne $agentProcess) {
        $agentProcess.Refresh()
        if (-not $agentProcess.HasExited) {
            # Only terminate the temporary process tree started above, including uv's Python child.
            & taskkill.exe /PID $agentProcess.Id /T /F | Out-Null
        }
    }
    foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process') }
    Pop-Location
}
exit $evalExitCode