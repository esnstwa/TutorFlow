# Fresh study containers. This script never opens the working TutorFlow database.
param(
    [string]$JudgeImage = 'tutorflow-gvisor-acceptance:local',
    [string]$SandboxImage = 'tutorflow-python-sandbox:3.12-v1'
)
$ErrorActionPreference = 'Stop'
$root = git -C $PSScriptRoot rev-parse --show-toplevel
$python = Join-Path $root '.venv/Scripts/python.exe'
Set-Location $root

function Invoke-Docker {
    docker @args
    if ($LASTEXITCODE) { throw "Docker returned $LASTEXITCODE" }
}

if (docker ps -a --format '{{.Names}}' | Where-Object { $_ -like 'tf-pz4-*' }) {
    throw 'The target study containers already exist. Use another clean lab or preserve the previous run first.'
}
Invoke-Docker image inspect $JudgeImage --format '{{.Id}}'
Invoke-Docker image inspect $SandboxImage --format '{{.Id}}'
Invoke-Docker network create tf-pz4-lab
Invoke-Docker run -d --name tf-pz4-pg --network tf-pz4-lab --network-alias db -p 127.0.0.1:55484:5432 -e POSTGRES_DB=pz04_lab -e POSTGRES_USER=postgres -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16
Invoke-Docker run -d --name tf-pz4-redis --network tf-pz4-lab --network-alias redis redis:7-alpine
Invoke-Docker volume create tf-pz4-judge-socket
Invoke-Docker run -d --name tf-pz4-dind --network none --privileged --mount source=tf-pz4-judge-socket,target=/judge-socket $JudgeImage dockerd --host=unix:///judge-socket/docker.sock --add-runtime=runsc=/usr/local/bin/runsc --storage-driver=vfs --bridge=none --iptables=false
Invoke-Docker build -t tf-pz4-runner:local runner
$revision = git rev-parse 243a921f0b4a08f00042ddfadf76a2ac45c94bd0
Invoke-Docker build --build-arg "TUTORFLOW_GIT_SHA=$revision" -t tf-pz4-app:local .
$sock = 'unix:///judge-socket/docker.sock'
Invoke-Docker exec tf-pz4-dind docker -H $sock info --format '{{with index .Runtimes "runsc"}}{{.Path}}{{end}}'
Invoke-Docker exec tf-pz4-dind runsc --version
$tar = New-TemporaryFile
try {
    Invoke-Docker save -o $tar.FullName $SandboxImage
    & $python -c 'import subprocess,sys; f=open(sys.argv[1],"rb"); subprocess.run("docker exec -i tf-pz4-dind docker -H unix:///judge-socket/docker.sock load".split(),stdin=f,check=True)' $tar.FullName
    if ($LASTEXITCODE) { throw 'Could not load sandbox into the private daemon' }
} finally {
    Remove-Item -LiteralPath $tar.FullName
}
Invoke-Docker exec tf-pz4-dind docker -H $sock tag $SandboxImage tutorflow-python-sandbox:3.12-v1
Invoke-Docker exec tf-pz4-dind docker -H $sock run --rm --runtime=runsc --network=none --entrypoint=python tutorflow-python-sandbox:3.12-v1 --version
Invoke-Docker run -d --name tf-pz4-runner --network tf-pz4-lab --network-alias runner -p 127.0.0.1:58404:8090 --mount source=tf-pz4-judge-socket,target=/var/run -e RUNNER_SLOTS=4 tf-pz4-runner:local
$env:DATABASE_URL = 'postgresql+psycopg://postgres@127.0.0.1:55484/pz04_lab'
& $python -m alembic upgrade head
if ($LASTEXITCODE) { throw 'Lab migration failed' }
