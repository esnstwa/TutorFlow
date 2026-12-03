$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..\..\..\..')
try {
    $ruff = '.\.venv-ruff\Scripts\ruff.exe'
    $config = 'docs/mdk03.02/pz03/ksenia/ruff-r1.toml'
    $source = 'app/student/assignments.py'
    $sourceHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash
    $trackedDiffBefore = (git diff HEAD --binary) -join "`n"
    git branch --show-current
    git rev-parse HEAD
    & $ruff --version
    Write-Output "CONFIG: $config"
    Get-Content -LiteralPath $config
    foreach ($scope in @($source, 'app/student')) {
        Write-Output "COMMAND: $ruff check --no-cache --config $config --output-format concise $scope"
        & $ruff check --no-cache --config $config --output-format concise $scope
        if ($LASTEXITCODE -ne 0) { throw "Unexpected findings or analyzer failure: $LASTEXITCODE" }
        Write-Output 'EXIT_CODE=0'
    }

    $temporaryCode = Join-Path ([IO.Path]::GetTempPath()) ('tutorflow-r1-' + [guid]::NewGuid().ToString('N') + '.py')
    try {
        $original = [IO.File]::ReadAllText((Join-Path (Get-Location).Path $source))
        $control = $original.Replace('"title": homework.title,', '"title": r1_control_homework.title,')
        if ($control -eq $original) { throw 'Control replacement was not applied.' }
        [IO.File]::WriteAllText($temporaryCode, $control, [Text.UTF8Encoding]::new($false))
        Write-Output 'CONTROL ONLY: temporary copy; homework.title -> r1_control_homework.title (undefined name, F821).'
        Write-Output "COMMAND: $ruff check --no-cache --config $config --output-format concise $temporaryCode"
        & $ruff check --no-cache --config $config --output-format concise $temporaryCode
        $controlExit = $LASTEXITCODE
        Write-Output "EXIT_CODE=$controlExit"
        if ($controlExit -ne 1) { throw 'Expected analyzer finding exit code 1.' }
    }
    finally {
        if (Test-Path -LiteralPath $temporaryCode) { Remove-Item -LiteralPath $temporaryCode }
    }
    if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne $sourceHash) {
        throw 'Source hash changed.'
    }
    Write-Output "SOURCE_SHA256_BEFORE_AND_AFTER=$sourceHash"
    Write-Output 'CONTROL_COPY_REMOVED=True'
    $trackedDiffAfter = (git diff HEAD --binary) -join "`n"
    if ($trackedDiffAfter -cne $trackedDiffBefore) { throw 'Tracked diff changed during reproduction.' }
    Write-Output 'TRACKED_DIFF_UNCHANGED=True'
    $global:LASTEXITCODE = 0
}
finally { Pop-Location }
