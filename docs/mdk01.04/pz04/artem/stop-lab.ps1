$ErrorActionPreference = 'Stop'
$names = @('tf-pz4-dispatch','tf-pz4-events','tf-pz4-worker-1','tf-pz4-worker-2',
           'tf-pz4-runner','tf-pz4-dind','tf-pz4-redis','tf-pz4-pg')
$running = @(docker ps --format '{{.Names}}' | Where-Object { $_ -in $names })
if ($LASTEXITCODE) { throw 'Docker is unavailable' }
if ($running) {
    docker stop @running
    if ($LASTEXITCODE) { throw 'Some study containers did not stop' }
}
