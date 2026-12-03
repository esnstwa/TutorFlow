# Р5 — ретроспективное review PR №16

Чек-лист и вывод — [review.md](review.md), опубликованные ссылки — [links.md](links.md). Review проведено после слияния. Версии/средства — versions.json; неизменное правило — rules.md. Метрики — metrics.json/txt; диагностика — ruff-before/after.json; тесты — tests-before/after.txt; исторический CI — historical-ci.json. Абсолютные пути в диагностике заменены относительными, локальные пути предупреждений — `<after-checkout>`, результаты и сообщения сохранены. Вместо двух полных одинаковых ответов календаря включены итог и SHA-256 по каждому из восьми наборов (compatibility.txt, compatibility-hashes.json). Исходные локальные данные не перезаписывались.

## Воспроизведение

Из корня публикационной копии; Git, uvx и PowerShell. Две копии detached, публикационные ветки не создаются:

```powershell
$materials = Join-Path $PWD 'docs/mdk03.02/pz03/ksenia/r5'
$work = Join-Path ([IO.Path]::GetTempPath()) ('tutorflow-r5-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work | Out-Null
git clone --quiet --no-checkout https://github.com/esnstwa/TutorFlow.git (Join-Path $work 'before')
git clone --quiet --no-checkout https://github.com/esnstwa/TutorFlow.git (Join-Path $work 'after')
git -C (Join-Path $work 'after') fetch origin refs/pull/16/head
git -C (Join-Path $work 'before') checkout --detach a252c5c00b92005a15b8c9fcc74d5fcbd8c7caf8
git -C (Join-Path $work 'after') checkout --detach 31b593dc86a625bdfa6ec7320c5a40d96bad4e1c
uvx --python 3.13.7 --from radon==6.0.1 python (Join-Path $materials 'metrics_reproduce.py') $work
```

Ruff 0.15.9: из before запустить следующую команду с `app/services.py`; из after — с перечисленными пятью файлами. Одинаковые параметры, ожидается exit 1 из-за 2 и 5 разобранных диагностик соответственно:

```powershell
uvx --python 3.13.7 --from ruff==0.15.9 ruff check --isolated --target-version py312 --select F,E7,E9,B,DTZ,PERF,C4,PLE,PLW,SIM,RET --output-format json app/services.py
uvx --python 3.13.7 --from ruff==0.15.9 ruff check --isolated --target-version py312 --select F,E7,E9,B,DTZ,PERF,C4,PLE,PLW,SIM,RET --output-format json app/services.py app/schedule/calendar.py app/schedule/sqlalchemy_source.py tests/test_schedule_calendar.py tests/test_schedule_calendar_sqlalchemy.py
```

Окружение приложения общее для обеих исторических ревизий: их pyproject.toml и uv.lock совпадают. В исходном прогоне CPython 3.14.7; uv 0.11.21:

```powershell
uv sync --locked --extra dev --project (Join-Path $work 'after') --python 3.14.7
$appPython = Join-Path $work 'after/.venv/Scripts/python.exe'
Push-Location (Join-Path $work 'before')
& $appPython -m pytest -q tests/test_schedule_pz02.py
Pop-Location
Push-Location (Join-Path $work 'after')
& $appPython -m pytest -q tests/test_schedule_pz02.py tests/test_schedule_calendar.py tests/test_schedule_calendar_sqlalchemy.py
Pop-Location
```

Ожидаются 36 и 47 passed, по одному исторически зафиксированному предупреждению Starlette/httpx. Для Linux путь интерпретатора — `after/.venv/bin/python`.

Точное сравнение календаря, используя одну SQLAlchemy-фикстуру для обеих версий:

```powershell
$probe = Join-Path $materials 'compare_calendar.py'
$fixture = Join-Path $work 'after/tests/test_schedule_calendar_sqlalchemy.py'
$env:PYTHONIOENCODING = 'utf-8'
$answers = @{}
foreach ($revision in @('before', 'after')) {
    Push-Location (Join-Path $work $revision)
    $env:PYTHONPATH = $PWD.Path
    $answers[$revision] = (& $appPython $probe --fixture $fixture | ConvertFrom-Json).cases
    if ($LASTEXITCODE -ne 0) { throw 'Проверка календаря не выполнена' }
    Pop-Location
}
Remove-Item Env:PYTHONPATH
$a = $answers['before'] | ConvertTo-Json -Depth 100 -Compress
$b = $answers['after'] | ConvertTo-Json -Depth 100 -Compress
if ($a -cne $b) { throw 'Ответы различаются' }
'Все 8 ответов совпали'
```

Адаптация metrics_reproduce.py добавляет только явный путь к изолированным before/after; правило и выбор функций не изменены. Воспроизведение не перезаписывает исторические результаты. SHA-256 в compatibility-hashes.json вычислены для UTF-8 JSON каждого case с sort_keys=True и separators=(',', ':').
