# Рисунок 4 — проверка исправленной учебной версии

Исправленная версия: `695691c524fa83d070e5434eb2014df52fc73e2b`. Дефектный commit `02200bdea6b85bb4d6c4260888f6d024c6dad103` сохранён как родитель и в локальной резервной Git bundle; существующие теги не меняются. Тест тот же: SHA-256 `7123a96d89ca3e96bf3c8c21ff89d8be2becd9d60506e528fc2f190eedc84687`.

## Команды PowerShell

Один новый каталог для нового пользовательского запуска. Вывод выбранного теста — с -X dev и ResourceWarning. Полный pytest — обычный быстрый набор, без специального флага включения отказов и без глобального APP_ENV=test. Этот APP_ENV нарушает проверку производственного значения по умолчанию; окружение для отдельных сценариев задают существующие fixture. PYTHONUTF8 согласует также декодирование вложенных процессов внутри тестов, а PYTHONIOENCODING — их stdout/stderr.

```powershell
chcp 65001
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
Set-Location 'D:\TutorFlow-pz04-r3'
$Python = 'D:\TutorFlow-student-attachment-r45\.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:DATABASE_URL = 'sqlite+pysqlite:///:memory:'
Remove-Item Env:APP_ENV -ErrorAction SilentlyContinue
Remove-Item Env:TUTORFLOW_ATTACHMENT_FAULTS -ErrorAction SilentlyContinue
$Run = Join-Path 'D:\TutorFlow-pz04-r3-fixed-user-runs' (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
New-Item -ItemType Directory -Path $Run -ErrorAction Stop | Out-Null
$env:TUTORFLOW_RELEASE_EVIDENCE = $Run
git rev-parse HEAD
& $Python -u -B -X dev -W always::ResourceWarning -m pytest -vv -s --tb=short -ra -p no:cacheprovider 'tests/test_student_attachment_storage.py::test_failure_after_open_closes_the_real_file[disconnect]' --basetemp="$Run/target-tmp" 2>&1 | Tee-Object "$Run/target-console.txt"
$LASTEXITCODE
Remove-Item Env:TUTORFLOW_RELEASE_EVIDENCE -ErrorAction SilentlyContinue
& $Python -u -B -m pytest -q -ra -p no:cacheprovider --basetemp="$Run/full-tmp" 2>&1 | Tee-Object "$Run/full-console.txt"
$LASTEXITCODE
```

Переменная TUTORFLOW_RELEASE_EVIDENCE управляет только сохранением JSON, а не включением теста. Перед полным набором она убирается, чтобы общий запуск не пытался перезаписать выбранный результат. Не использовать каталог рисунка 3: его FAIL-доказательства сохраняются отдельно. Временные файлы обоих запусков находятся на D:, исключая ранее встречавшееся расхождение относительных путей между дисками.

Если в рисунок требуется включить весь тестовый контур проекта, JavaScript-команды из текущего Quality Gate:

```powershell
node --test tests/auth-wizard.test.cjs tests/student-lifecycle.test.cjs tests/test_student_cabinet_dashboard.cjs
node tests/test_session_fetch.cjs
```

## Что показать

На рисунке 4 должны читаться исправленный SHA, команды, DISCONNECT с подтверждением abc/первичной ошибки, AFTER_APPLICATION: real_file_closed=True, staging=False, final=False; DATA: previous_preserved=True; GC_DIAGNOSTIC: ResourceWarning=0; CLEANUP без открытых файлов и ошибок; PASSED выбранного теста и успешная сводка полного pytest. Отсутствие ResourceWarning относится к сценарию дефекта. Отдельное существующее предупреждение Starlette/httpx полного набора не является этим ResourceWarning и не скрывается.

Полный набор занимает больше времени, чем выбранный тест. После окончания можно увеличить высоту окна и уменьшить шрифт терминала для читаемого снимка; не подменять строки результатами прошлого запуска и не обрезать итог. Показатели времени нового запуска могут отличаться. Это инструкция для самостоятельного прогона; рисунок автор делает самостоятельно.
