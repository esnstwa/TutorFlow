param(
    [Parameter(Mandatory=$true)][string]$Original,
    [Parameter(Mandatory=$true)][string]$OutputPath,
    [ValidateSet('Cpu','Local','Docker','Resume','Queue')][string]$Phase
)
$ErrorActionPreference = 'Stop'
$root = git -C $PSScriptRoot rev-parse --show-toplevel
$python = Join-Path $root '.venv/Scripts/python.exe'
$env:PYTHONPATH = $root
$env:PYTHONIOENCODING = 'utf-8'
$env:PZ04_LAB_DB = 'pz04_lab_review'
Set-Location $root
New-Item -ItemType Directory -Force $OutputPath | Out-Null
$out = (Resolve-Path -LiteralPath $OutputPath).Path
function Invoke-Docker {
    docker @args
    if ($LASTEXITCODE) { throw "Docker returned $LASTEXITCODE" }
}
function Invoke-Study([string]$File, [string[]]$Arguments, [string]$Log) {
    & $python (Join-Path $PSScriptRoot $File) @Arguments | Tee-Object (Join-Path $out $Log)
    if ($LASTEXITCODE) { throw "$File exited with $LASTEXITCODE" }
}

$env:DATABASE_URL = 'sqlite+pysqlite:///:memory:'
if ($Phase -eq 'Cpu') {
    $env:DATABASE_URL = 'sqlite+pysqlite:///:memory:'
    if ((Test-Path -LiteralPath (Join-Path $out 'cpu-status.txt')) -and
        (Get-Content -Raw -LiteralPath (Join-Path $out 'cpu-status.txt')) -match 'calendar=[1-9]') {
        $diagnostic = Join-Path $out 'cpu-diagnostic-12'
        New-Item -ItemType Directory -Force $diagnostic | Out-Null
        foreach ($name in @('calendar-cpu.json','calendar-cpu.console.txt','calendar-cpu-input.json','calendar-cpu-input.sha256')) {
            Move-Item -LiteralPath (Join-Path $out $name) -Destination $diagnostic
        }
        $logFile = Join-Path $out 'cpu-confirmation-telemetry.jsonl'
        $job = Start-Job -ArgumentList $logFile -ScriptBlock {
            param($log)
            while ($true) {
                $os = Get-CimInstance Win32_OperatingSystem
                $cpu = Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'"
                [pscustomobject]@{
                    time = Get-Date -Format o
                    free_kib = $os.FreePhysicalMemory
                    load_pct = $cpu.PercentProcessorTime
                    frequency_mhz = $cpu.ProcessorFrequency
                    performance_limit_pct = $cpu.PercentPerformanceLimit
                } | ConvertTo-Json -Compress | Add-Content -Encoding utf8 -LiteralPath $log
                Start-Sleep -Seconds 15
            }
        }
        try {
            Invoke-Study 'execution.py' @('cpu','calendar',$out,'--review-warmup','--minimum-warmup-drop','0.05') 'calendar-cpu.console.txt'
        } finally { Stop-Job $job; Remove-Job $job }
    }

    return
}

if ($Phase -eq 'Local') {
    Invoke-Study 'review_lock_cost.py' @($Original,$out) 'cost.console.txt'
    Invoke-Study 'calendar_io.py' @($out,'--scope','original','--review-warmup') 'calendar-ab-pz02.console.txt'
    Invoke-Study 'verify_pz02_joined.py' @() 'joined-pz02-pytest.txt'
    return
}

# Reuse only the stopped, dedicated fixture containers. Preserve the original measurement database.
$infrastructure = @('tf-pz4-pg','tf-pz4-redis','tf-pz4-dind','tf-pz4-runner')
$queue = $Phase -eq 'Queue'
if ($queue) { $env:PZ04_LAB_DB = 'pz04_lab_confirm' }
$prefix = if ($queue) { 'tf-pz4-confirm' } else { 'tf-pz4-review' }
$broker = if ($queue) { 2 } else { 1 }
$observerNames = @("$prefix-events","$prefix-dispatch")
$workers = @("$prefix-worker-1","$prefix-worker-2")
if (docker ps -a --format '{{.Names}}' | Where-Object { $_ -in $observerNames -or $_ -in $workers }) {
    throw 'Review containers already exist. Preserve the earlier output and use a clean fixture.'
}
$trace = $null
try {
    Invoke-Docker start @infrastructure
    $sock = 'unix:///judge-socket/docker.sock'
    $ready = $false
    $runtime = ''
    for ($i=0; $i -lt 30; $i++) {
        $ready = ((docker exec tf-pz4-pg pg_isready -U postgres) -match 'accepting connections')
        $runtime = docker exec tf-pz4-dind docker -H $sock info --format '{{with index .Runtimes "runsc"}}{{.Path}}{{end}}'
        if ($ready -and $runtime) { break }
        Start-Sleep -Seconds 2
    }
    if (-not ($ready -and $runtime)) { throw 'PostgreSQL or runsc could not be verified' }
    $env:DATABASE_URL = "postgresql+psycopg://postgres@127.0.0.1:55484/$env:PZ04_LAB_DB"
    if ($Phase -eq 'Resume') {
        $diagnostic = Join-Path $out 'io-diagnostic-12'
        New-Item -ItemType Directory -Force $diagnostic | Out-Null
        foreach ($name in @('calendar-io.json','calendar-io.console.txt')) {
            Move-Item -LiteralPath (Join-Path $out $name) -Destination $diagnostic
        }
        Start-Sleep -Seconds 20
        Invoke-Study 'calendar_io.py' @($out,'--scope','scaled','--review-warmup','--retained-snapshot') 'calendar-io.console.txt'
    } else {
        Invoke-Docker exec tf-pz4-pg psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $env:PZ04_LAB_DB"
        & $python -m alembic upgrade head
        if ($LASTEXITCODE) { throw 'Review database migration failed' }
        if ($queue) {
            $fixture = Join-Path $out 'queue-fixture'
            New-Item -ItemType Directory $fixture | Out-Null
            $env:PYTHONPATH = "$root;$PSScriptRoot"
            & $python -c "from calendar_io import scaled_data; from pathlib import Path; import sys; ctx=scaled_data(Path(sys.argv[1])); ctx.__enter__(); ctx.__exit__(None,None,None)" $fixture
            if ($LASTEXITCODE -or (Get-FileHash "$fixture/scaled-input.json").Hash -ne (Get-FileHash "$out/scaled-input.json").Hash) { throw 'Fixture mismatch' }
            Invoke-Docker exec tf-pz4-dind $runtime --version
        } else {
            Invoke-Study 'calendar_io.py' @($out,'--scope','scaled','--review-warmup') 'calendar-io.console.txt'
        }
    }
    Copy-Item -LiteralPath (Join-Path $Original 'replay.json') -Destination $out
    $mount = "type=bind,source=$PSScriptRoot,target=/study,readonly"
    $envArgs = @('-e','PYTHONPATH=/app:/study','-e',"PZ04_LAB_DB=$env:PZ04_LAB_DB",
                 '-e',"PROGRAMMING_REDIS_URL=redis://redis:6379/$broker",
                 '-e',"DATABASE_URL=postgresql+psycopg://postgres@db/$env:PZ04_LAB_DB")
    Invoke-Docker run -d --name "$prefix-events" --network tf-pz4-lab --mount $mount @envArgs tf-pz4-app:local python -u /study/celery_lab.py events
    Invoke-Docker run -d --name "$prefix-dispatch" --network tf-pz4-lab --mount $mount @envArgs tf-pz4-app:local python -u /study/celery_lab.py dispatch
    $docker = (Get-Command docker.exe).Source
    $trace = Start-Process -FilePath $docker -WindowStyle Hidden -PassThru -ArgumentList @(
        'exec','tf-pz4-dind','docker','-H',$sock,'events','--filter','type=container','--format','"{{json .}}"'
    ) -RedirectStandardOutput (Join-Path $out 'celery-docker-events.jsonl') -RedirectStandardError (Join-Path $out 'celery-docker-events.stderr.txt')
    try {
        Start-Sleep -Seconds 2
        Invoke-Study 'celery_lab.py' @('run',$out) 'celery.console.txt'
    } finally {
        foreach ($spec in @("$prefix-events:celery-events","$prefix-dispatch:celery-dispatch")) {
            $name,$log = $spec.Split(':')
            Start-Process -FilePath $docker -WindowStyle Hidden -Wait -ArgumentList @('logs',$name) -RedirectStandardOutput (Join-Path $out "$log.jsonl") -RedirectStandardError (Join-Path $out "$log.stderr.txt")
        }
        if ($trace) { Stop-Process -Id $trace.Id -ErrorAction SilentlyContinue }
    }
} finally {
    $running = @(docker ps --format '{{.Names}}' | Where-Object { $_ -in ($observerNames + $workers + $infrastructure) })
    if ($running) { Invoke-Docker stop @running }
}
