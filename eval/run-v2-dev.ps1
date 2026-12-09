param(
    [ValidateRange(1, 10)]
    [int]$Repeat = 1,
    [string]$BaselineDir,
    [switch]$ValidateOnly,
    [switch]$Judge
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$manifestPath = Join-Path $root 'eval/datasets/benchmark_v2_dev_43.json'
$manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$allIds = @()
foreach ($suite in $manifest.suites) {
    $dataset = Join-Path $root $suite.dataset
    $actual = (Get-FileHash -LiteralPath $dataset -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $suite.sha256) { throw "Frozen dataset changed: $($suite.dataset)" }
    $content = Get-Content -LiteralPath $dataset -Raw -Encoding UTF8
    if ($dataset.EndsWith('.json')) {
        $ids = @((ConvertFrom-Json $content).cases | ForEach-Object { $_.scenarioId })
    } else {
        $ids = @([regex]::Matches($content, '(?m)^\s+- scenarioId:\s*([A-Za-z0-9_-]+)\s*$') |
            ForEach-Object { $_.Groups[1].Value })
    }
    if ($ids.Count -ne $suite.cases -or (@($ids | Select-Object -Unique)).Count -ne $ids.Count) {
        throw "Unexpected scenario IDs: $($suite.dataset)"
    }
    $allIds += $ids
}
if ((@($allIds | Select-Object -Unique)).Count -ne $allIds.Count) {
    throw 'Duplicate scenario IDs across suites.'
}
if ($ValidateOnly) {
    Write-Host "Validated $($allIds.Count) unique scenarios and every SHA-256."
    exit 0
}

$python = Join-Path $root 'agent-service/.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Project Python missing: $python" }
function Get-SourceFingerprint([string]$path) {
    $items = Get-ChildItem -LiteralPath $path -Recurse -File |
        Where-Object { $_.Extension -in '.py', '.java', '.sql', '.yaml', '.yml' } |
        Sort-Object FullName |
        ForEach-Object { $_.FullName.Substring($root.Length) + ':' + (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes(($items -join "`n"))
        return [BitConverter]::ToString($hash.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant()
    } finally { $hash.Dispose() }
}
function Get-ModelSetting([string]$name) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ($value) { return $value }
    $envFile = Join-Path $root 'agent-service/.env'
    if (Test-Path -LiteralPath $envFile) {
        $line = Get-Content -LiteralPath $envFile -Encoding UTF8 |
            Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -Last 1
        if ($line) { return (($line -split '=', 2)[1]).Trim().Trim('"', "'") }
    }
    return $null
}
$modelName = Get-ModelSetting 'MODEL_NAME'
$modelBaseUrl = Get-ModelSetting 'MODEL_BASE_URL'
$modelBaseUrlHash = $null
if ($modelBaseUrl) {
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($modelBaseUrl)
        $modelBaseUrlHash = [BitConverter]::ToString($hash.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant()
    } finally { $hash.Dispose() }
}
$metadata = [ordered]@{
    benchmarkId = $manifest.benchmarkId
    startedAtUtc = [DateTime]::UtcNow.ToString('o')
    repeat = $Repeat
    manifestSha256 = (Get-FileHash -LiteralPath $manifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
    javaFingerprint = Get-SourceFingerprint (Join-Path $root 'commerce-backend/src/main')
    agentFingerprint = Get-SourceFingerprint (Join-Path $root 'agent-service/app')
    modelName = $modelName
    modelBaseUrlSha256 = $modelBaseUrlHash
    replyReview = [bool]$Judge
}
if ($BaselineDir) {
    $BaselineDir = (Resolve-Path -LiteralPath $BaselineDir).Path
    $baselineMeta = Get-Content -LiteralPath (Join-Path $BaselineDir 'metadata.json') -Raw -Encoding UTF8 |
        ConvertFrom-Json
    if ($baselineMeta.repeat -ne $Repeat -or
        $baselineMeta.manifestSha256 -ne $metadata.manifestSha256 -or
        $baselineMeta.javaFingerprint -ne $metadata.javaFingerprint) {
        throw 'Baseline repeat, manifest or Java fixture source differs; not a paired comparison.'
    }
    if ($baselineMeta.modelName -ne $metadata.modelName -or
        $baselineMeta.modelBaseUrlSha256 -ne $metadata.modelBaseUrlSha256) {
        Write-Warning 'Model or provider setting differs from baseline; comparison includes that change.'
    }
    $metadata['baselineDir'] = $BaselineDir
}
$label = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff')
$runDir = Join-Path $root "eval/reports/v2-dev-$label"
New-Item -ItemType Directory -Path $runDir | Out-Null
$metadata | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $runDir 'metadata.json') -Encoding UTF8
$reports = @()
foreach ($suite in $manifest.suites) {
    $report = Join-Path $runDir "$($suite.name).json"
    $reports += $report
    Write-Host "Running $($suite.name): $($suite.cases) scenarios x $Repeat"
    $runArgs = @('eval/inspect_tasks/run.py', '--dataset', $suite.dataset, '--repeat', "$Repeat", '--out', $report)
    if ($Judge) { $runArgs += '--judge-from-agent-config' }
    & $python @runArgs
    if ($LASTEXITCODE -ne 0) { throw "Evaluation stopped: $($suite.name); see Inspect log." }
}
$score = Join-Path $runDir 'score.json'
$scoreArgs = @('eval/tools/benchmark_score.py', '--manifest', $manifestPath, '--reports') +
    $reports
if ($BaselineDir) {
    $before = @($manifest.suites | ForEach-Object { Join-Path $BaselineDir "$($_.name).json" })
    $scoreArgs += @('--baseline') + $before
}
$scoreArgs += @('--out', $score)
& $python @scoreArgs
if ($LASTEXITCODE -ne 0) { throw 'Reports are incomplete or have infrastructure errors; no score published.' }
if ($Judge) {
    $sidecars = @($manifest.suites | ForEach-Object { Join-Path $runDir "$($_.name).reply-review.json" })
    $review = Join-Path $runDir 'reply-review.json'
    & $python 'eval/tools/reply_review.py' '--reports' @sidecars '--out' $review
    if ($LASTEXITCODE -ne 0) { throw 'Reply review reports are incomplete; the business score is unaffected.' }
}
Write-Host "Completed report: $score"
