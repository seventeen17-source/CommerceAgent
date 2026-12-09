param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('baseline', 'candidate')]
    [string]$Stage,
    [ValidateRange(1, 10)]
    [int]$Repeat = 1,
    [string]$BaselineDir,
    [switch]$ValidateOnly
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$manifest = Get-Content 'eval/datasets/benchmark_core_v1.json' -Raw -Encoding UTF8 | ConvertFrom-Json
$python = Join-Path $root 'agent-service/.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Project Python not found: $python" }

foreach ($suite in $manifest.suites) {
    $actual = (Get-FileHash -LiteralPath $suite.dataset -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $suite.sha256) { throw "Frozen dataset changed: $($suite.dataset)" }
}
if ($ValidateOnly) {
    Write-Host "Manifest and dataset hashes verified: $($manifest.benchmarkId)"
    exit 0
}

function Get-TreeFingerprint([string]$path) {
    $hashes = Get-ChildItem -LiteralPath $path -Recurse -File |
        Where-Object { $_.Extension -in '.py', '.java', '.sql', '.yaml', '.yml' } |
        Sort-Object FullName |
        ForEach-Object { $_.FullName.Substring($root.Length) + ':' + (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
    $bytes = [Text.Encoding]::UTF8.GetBytes(($hashes -join "`n"))
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Get-SafeSetting([string]$name) {
    $fromEnv = [Environment]::GetEnvironmentVariable($name)
    if ($fromEnv) { return $fromEnv }
    $configFile = Join-Path $root 'agent-service/.env'
    if (-not (Test-Path -LiteralPath $configFile)) { return $null }
    $line = Get-Content -LiteralPath $configFile -Encoding UTF8 |
        Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -Last 1
    if ($line) { return (($line -split '=', 2)[1]).Trim().Trim('"', "'") }
    return $null
}

function Get-PublicModelConfig {
    $config = @{}
    $config['MODEL_NAME'] = Get-SafeSetting 'MODEL_NAME'
    $url = Get-SafeSetting 'MODEL_BASE_URL'
    if ($url) {
        $sha = [Security.Cryptography.SHA256]::Create()
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes($url)
            $config['MODEL_BASE_URL_SHA256'] = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant()
        } finally { $sha.Dispose() }
    } else {
        $config['MODEL_BASE_URL_SHA256'] = $null
    }
    return $config
}

$runLabel = $Stage + '-' + [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff')
$runDir = Join-Path $root ("eval/reports/core-v1-" + $runLabel)
if (Test-Path -LiteralPath $runDir) { throw "Run directory already exists; preserving previous evidence: $runDir" }
New-Item -ItemType Directory -Force -Path $runDir | Out-Null
$metaPath = Join-Path $runDir 'metadata.json'
$metadata = [ordered]@{
    benchmarkId = $manifest.benchmarkId
    stage = $Stage
    repeat = $Repeat
    startedAtUtc = [DateTime]::UtcNow.ToString('o')
    datasets = @($manifest.suites | ForEach-Object { @{ name = $_.name; sha256 = $_.sha256 } })
    publicModelConfig = Get-PublicModelConfig
    javaFingerprint = Get-TreeFingerprint (Join-Path $root 'commerce-backend/src/main')
    agentFingerprint = Get-TreeFingerprint (Join-Path $root 'agent-service/app')
    environmentOverrides = @{}
}
foreach ($name in @('AGENT_MAX_CLARIFICATIONS', 'AGENT_MAX_TOTAL_CLARIFICATIONS',
                   'AGENT_MAX_STEPS', 'AGENT_MAX_TOTAL_STEPS', 'AGENT_CONTEXT_COMPRESSION_ENABLED',
                   'EVAL_AGENT_BASE', 'EVAL_JAVA_BASE')) {
    $metadata.environmentOverrides[$name] = Get-SafeSetting $name
}

if ($Stage -eq 'candidate') {
    if (-not $BaselineDir) {
        $latest = Get-ChildItem (Join-Path $root 'eval/reports') -Directory -Filter 'core-v1-baseline-*' |
            Where-Object { (Test-Path (Join-Path $_.FullName 'score.json')) -and (Test-Path (Join-Path $_.FullName 'metadata.json')) } |
            Sort-Object Name -Descending | Select-Object -First 1
        if (-not $latest) { throw 'No completed baseline found; run -Stage baseline first.' }
        $BaselineDir = $latest.FullName
    }
    $BaselineDir = (Resolve-Path -LiteralPath $BaselineDir).Path
    $baseMetaPath = Join-Path $BaselineDir 'metadata.json'
    if (-not (Test-Path -LiteralPath $baseMetaPath)) { throw 'Baseline metadata missing; run baseline first.' }
    $base = Get-Content -LiteralPath $baseMetaPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $metadata['baselineDir'] = $BaselineDir
    if ($base.repeat -ne $Repeat -or $base.javaFingerprint -ne $metadata.javaFingerprint) {
        throw 'Repeat count or Java business/fixture source changed; this is a different benchmark environment.'
    }
    for ($index = 0; $index -lt $manifest.suites.Count; $index++) {
        if ($base.datasets[$index].name -ne $metadata.datasets[$index].name -or
            $base.datasets[$index].sha256 -ne $metadata.datasets[$index].sha256) {
            throw 'Dataset hashes changed since baseline.'
        }
    }
    foreach ($name in @('MODEL_NAME', 'MODEL_BASE_URL_SHA256')) {
        if ($base.publicModelConfig.$name -ne $metadata.publicModelConfig[$name]) {
            Write-Warning "$name changed: this comparison also measures a model/provider change."
        }
    }
    foreach ($name in $metadata.environmentOverrides.Keys) {
        if ($base.environmentOverrides.$name -ne $metadata.environmentOverrides[$name]) {
            Write-Warning "$name changed: this comparison also measures a configuration change."
        }
    }
}

$metadata | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $metaPath -Encoding UTF8
$reports = @()
foreach ($suite in $manifest.suites) {
    $out = Join-Path $runDir ($suite.name + '.json')
    $reports += $out
    Write-Host "Running $($suite.name) ($($suite.cases) cases, $Repeat attempt(s) each)..."
    & $python 'eval/inspect_tasks/run.py' '--dataset' $suite.dataset '--repeat' "$Repeat" '--out' $out
    if ($LASTEXITCODE -ne 0) { throw "Eval failed for $($suite.name); check terminal and Inspect log." }
}

$scorePath = Join-Path $runDir 'score.json'
if ($Stage -eq 'baseline') {
    & $python 'eval/tools/benchmark_score.py' '--reports' $reports[0] $reports[1] $reports[2] '--out' $scorePath
} else {
    $before = @($manifest.suites | ForEach-Object { Join-Path $BaselineDir ($_.name + '.json') })
    & $python 'eval/tools/benchmark_score.py' '--baseline' $before[0] $before[1] $before[2] '--reports' $reports[0] $reports[1] $reports[2] '--out' $scorePath
}
if ($LASTEXITCODE -ne 0) { throw 'Score check failed; do not use this run as comparable evidence.' }
Write-Host "Benchmark score: $scorePath"
