param(
    [Parameter(Mandatory=$true)][string]$OutputPath,
    [ValidateSet('CalendarCpu','Calendar','Grading','Chain','All')][string]$Phase = 'All'
)
$ErrorActionPreference = 'Stop'
$root = git -C $PSScriptRoot rev-parse --show-toplevel
$python = Join-Path $root '.venv/Scripts/python.exe'
$env:PYTHONPATH = $root
$env:PYTHONIOENCODING = 'utf-8'
$env:DATABASE_URL = 'postgresql+psycopg://postgres@127.0.0.1:55484/pz04_lab'
New-Item -ItemType Directory -Force $OutputPath | Out-Null
$output = (Resolve-Path -LiteralPath $OutputPath).Path
Set-Location $root

function Start-DockerTrace([string]$Log) {
    $docker = (Get-Command docker.exe).Source
    Start-Process -FilePath $docker -WindowStyle Hidden -PassThru -ArgumentList @(
        'exec','tf-pz4-dind','docker','-H','unix:///judge-socket/docker.sock','events',
        '--filter','type=container','--format','"{{json .}}"'
    ) -RedirectStandardOutput (Join-Path $output $Log) -RedirectStandardError (Join-Path $output "$Log.stderr")
}

function Save-ServiceOutput([string]$Container, [string]$Log) {
    $docker = (Get-Command docker.exe).Source
    $process = Start-Process -FilePath $docker -WindowStyle Hidden -Wait -PassThru -ArgumentList @('logs',$Container) -RedirectStandardOutput (Join-Path $output $Log) -RedirectStandardError (Join-Path $output "$Log.stderr")
    if ($process.ExitCode) { throw "Cannot collect output of $Container" }
}

function Invoke-Series([string]$File, [string[]]$Arguments, [string]$Log) {
    & $python (Join-Path $PSScriptRoot $File) @Arguments | Tee-Object (Join-Path $output $Log)
    if ($LASTEXITCODE) { throw "$File exited with $LASTEXITCODE" }
}

if ($Phase -in @('CalendarCpu','All')) {
    Invoke-Series 'execution.py' @('cpu','calendar',$output) 'calendar-cpu.console.txt'
}
if ($Phase -in @('Calendar','All')) {
    Invoke-Series 'execution.py' @('race','calendar',$output) 'calendar-race.console.txt'
    Invoke-Series 'calendar_io.py' @($output) 'calendar-io.console.txt'
}
if ($Phase -in @('Grading','All')) {
    Invoke-Series 'runner_io.py' @('capture',$output) 'capture.console.txt'
    Invoke-Series 'execution.py' @('cpu','grading',$output,'--replay',(Join-Path $output 'replay.json')) 'grading-cpu.console.txt'
    Invoke-Series 'execution.py' @('race','grading',$output) 'grading-race.console.txt'
    $trace = Start-DockerTrace 'runner-docker-events.jsonl'
    try {
        Invoke-Series 'runner_io.py' @('run',$output) 'runner-io.console.txt'
    } finally {
        Stop-Process -Id $trace.Id -ErrorAction SilentlyContinue
    }
}
if ($Phase -in @('Chain','All')) {
    $network = 'tf-pz4-lab'
    $image = 'tf-pz4-app:local'
    $mount = "type=bind,source=$PSScriptRoot,target=/study,readonly"
    $envArgs = @('-e','PYTHONPATH=/app:/study','-e','PROGRAMMING_REDIS_URL=redis://redis:6379/0',
                 '-e','DATABASE_URL=postgresql+psycopg://postgres@db/pz04_lab')
    docker run -d --name tf-pz4-events --network $network --mount $mount @envArgs $image python -u /study/celery_lab.py events
    if ($LASTEXITCODE) { throw 'Event receiver failed to start' }
    docker run -d --name tf-pz4-dispatch --network $network --mount $mount @envArgs $image python -u /study/celery_lab.py dispatch
    if ($LASTEXITCODE) { throw 'Dispatcher failed to start' }
    $trace = Start-DockerTrace 'celery-docker-events.jsonl'
    try {
        Start-Sleep -Seconds 2
        Invoke-Series 'celery_lab.py' @('run',$output) 'celery.console.txt'
    } finally {
        Save-ServiceOutput 'tf-pz4-dispatch' 'celery-dispatch.jsonl'
        Save-ServiceOutput 'tf-pz4-events' 'celery-events.jsonl'
        Stop-Process -Id $trace.Id -ErrorAction SilentlyContinue
        $services = @(docker ps --format '{{.Names}}' | Where-Object { $_ -in @('tf-pz4-dispatch','tf-pz4-events','tf-pz4-worker-1','tf-pz4-worker-2') })
        if ($services) { docker stop @services | Out-Null }
    }
}
