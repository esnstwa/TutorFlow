# Получение рисунка 3 — FAIL на учебной дефектной версии

Рабочее дерево: D:\TutorFlow-pz04-r3. Ветка: test/student-attachment-release-regression. Не использовать основное дерево ПР №4 и main для внесения дефекта. Дефектный SHA и SHA-256 теста указаны в evidence/versions.json после первого прогона.

```powershell
Set-Location 'D:\TutorFlow-pz04-r3'
$Python = 'D:\TutorFlow-student-attachment-r45\.venv\Scripts\python.exe'
$env:APP_ENV = 'test'
$env:DATABASE_URL = 'sqlite+pysqlite:///:memory:'
$env:PYTHONIOENCODING = 'utf-8'
$Run = Join-Path 'D:\TutorFlow-pz04-r3-user-runs' (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
New-Item -ItemType Directory -Path $Run -ErrorAction Stop | Out-Null
$env:TUTORFLOW_RELEASE_EVIDENCE = $Run
git rev-parse HEAD
& $Python -u -B -X dev -W always::ResourceWarning -m pytest -vv -s --tb=short -ra -p no:cacheprovider 'tests/test_student_attachment_storage.py::test_failure_after_open_closes_the_real_file[disconnect]' --basetemp="$Run/tmp" 2>&1 | Tee-Object "$Run/console.txt"
$LASTEXITCODE
Remove-Item Env:TUTORFLOW_RELEASE_EVIDENCE -ErrorAction SilentlyContinue
```

Ожидается exit 1 и FAILED вследствие closed=False до GC, а не ошибка конфигурации или уборки. На снимке должны читаться HEAD, команда, DISCONNECT с записью abc, AFTER_APPLICATION с реальным незакрытым объектом, первичная ошибка/сохранность, GC_DIAGNOSTIC/RESOURCE_WARNING (если есть), CLEANUP с open_files_remaining=0 и staging=False, причина assert и итог FAILED. Если всё не помещается, расширить окно; предупреждения и факты не скрывать. Показания ResourceWarning сохраняются как фактические, не имитируются.

Каталог должен быть новым: JSON не перезаписывается. preserved.bin в tmp — ранее существовавшие синтетические данные, его сохранение ожидаемо; это не оставленный открытый ресурс. После FAIL finally стенда освобождает объекты и убирает свой staging. При ненулевых CLEANUP open_files_remaining или errors снимок не считать подтверждением корректно завершённого опыта: сохранить журнал и сообщить о проблеме.
