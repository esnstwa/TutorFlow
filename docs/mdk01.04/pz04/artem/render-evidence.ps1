# Capture the actual views rendered by Edge from the logged experiments.
param([Parameter(Mandatory=$true)][string]$OutputPath, [string[]]$Views = @())
$ErrorActionPreference = 'Stop'
$output = (Resolve-Path -LiteralPath $OutputPath).Path
$target = Join-Path $output 'screenshots'
New-Item -ItemType Directory -Force $target | Out-Null
$edge = Join-Path ${env:ProgramFiles(x86)} 'Microsoft/Edge/Application/msedge.exe'
if (-not (Test-Path -LiteralPath $edge)) { throw 'Microsoft Edge is unavailable' }
$profile = Join-Path $env:TEMP ('tutorflow-pz04-render-' + [guid]::NewGuid().ToString('N'))
foreach ($view in Get-ChildItem -LiteralPath (Join-Path $output 'views') -Filter '*.html' | Where-Object { -not $Views -or $_.BaseName -in $Views } | Sort-Object Name) {
    $png = Join-Path $target ($view.BaseName + '.png')
    $url = ([uri]$view.FullName).AbsoluteUri
    $height = if ($view.BaseName -eq '01') { 1160 } else { 820 }
    $arguments = "--headless --disable-gpu --disable-extensions --no-first-run --user-data-dir=`"$profile`" --window-size=1440,$height --screenshot=`"$png`" `"$url`""
    $process = Start-Process -FilePath $edge -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -or -not (Test-Path -LiteralPath $png)) { throw "Capture failed for $($view.Name)" }
}
