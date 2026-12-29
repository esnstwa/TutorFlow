PS C:\Windows\system32> Set-Location 'D:\TutorFlow-pz04-r5-baseline'
PS D:\TutorFlow-pz04-r5-baseline>
PS D:\TutorFlow-pz04-r5-baseline> chcp 65001 | Out-Null
PS D:\TutorFlow-pz04-r5-baseline> $env:PYTHONUTF8 = '1'
PS D:\TutorFlow-pz04-r5-baseline> $env:PYTHONIOENCODING = 'utf-8'
PS D:\TutorFlow-pz04-r5-baseline> [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
PS D:\TutorFlow-pz04-r5-baseline> $OutputEncoding = [Console]::OutputEncoding
PS D:\TutorFlow-pz04-r5-baseline>
PS D:\TutorFlow-pz04-r5-baseline> git rev-parse HEAD
ed7bf025c2bf31d27ac4a5f0eccfd8370b1e640e
PS D:\TutorFlow-pz04-r5-baseline>
PS D:\TutorFlow-pz04-r5-baseline> $Python = '.\.venv\Scripts\python.exe'
PS D:\TutorFlow-pz04-r5-baseline> & $Python -VV
Python 3.12.13 (main, Aug  7 2026, 02:26:41) [MSC v.1944 64 bit (AMD64)]
PS D:\TutorFlow-pz04-r5-baseline>
PS D:\TutorFlow-pz04-r5-baseline> $PowerMode = Read-Host 'Подрежим питания Windows'
Подрежим питания Windows: Сбалансированный
PS D:\TutorFlow-pz04-r5-baseline> $Position = Read-Host 'Положение ноутбука'
Положение ноутбука: На столе, на ровной твёрдой поверхности
PS D:\TutorFlow-pz04-r5-baseline> $Cooling = Read-Host 'Условия охлаждения'
Условия охлаждения: Штатное охлаждение, без дополнительной подставки, вентиляционные отверстия свободны
PS D:\TutorFlow-pz04-r5-baseline>
PS D:\TutorFlow-pz04-r5-baseline> $Run = Join-Path 'D:\' ("TutorFlow-pz04-r5-baseline-{0}" -f (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
PS D:\TutorFlow-pz04-r5-baseline>
PS D:\TutorFlow-pz04-r5-baseline> & $Python -B -m experiments.password_verify_r5 --out $Run --windows-power-mode $PowerMode --laptop-position $Position --cooling $Cooling
COMPLETED: D:\TutorFlow-pz04-r5-baseline-20261229-204747-684
PS D:\TutorFlow-pz04-r5-baseline>
PS D:\TutorFlow-pz04-r5-baseline> $LASTEXITCODE
0
PS D:\TutorFlow-pz04-r5-baseline> $Run
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684
PS D:\TutorFlow-pz04-r5-baseline> Get-ChildItem -LiteralPath $Run -Recurse -File |
>>     Select-Object FullName, Length

FullName                                                                 Length
--------                                                                 ------
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684\admission.jsonl         94665
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684\artifact-manifest.json    672
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684\conditions.json          5077
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684\input.json                521
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684\operations.jsonl        37424
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684\preliminary.json         1190
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684\status.json               477
D:\TutorFlow-pz04-r5-baseline-20261229-204747-684\summary.json              630


PS D:\TutorFlow-pz04-r5-baseline>
PS D:\TutorFlow-pz04-r5-baseline> explorer.exe $Run