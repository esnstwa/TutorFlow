# Воспроизведение FAIL/PASS в отдельной копии

Проверено при интеграции. Не требуется публикация дефектной ветки, изменение main или учебный тег. Исходный commit **11f9742cd610e4b7565afe169afbc2399ef452fa** доступен в истории проекта; patch соответствует приложению исторической дефектной версии 02200bdea6b85bb4d6c4260888f6d024c6dad103. Тест берётся из исправной интеграционной версии. В отдельной копии HEAD остаётся baseline, а дефект задаётся незакоммиченным patch; это не выдаётся за commit 02200b.

Из корня опубликованной интеграционной версии (Python и зависимости уже установлены):

```powershell
chcp 65001
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$Source = (Get-Location).Path
$Python = 'D:\TutorFlow-student-attachment-r45\.venv\Scripts\python.exe'
$Copy = Join-Path 'D:\TutorFlow-pz04-defence' (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
git clone --no-checkout --no-hardlinks $Source $Copy
git -C $Copy checkout --detach 11f9742cd610e4b7565afe169afbc2399ef452fa
Copy-Item -LiteralPath "$Source/tests/test_student_attachment_storage.py" -Destination "$Copy/tests/test_student_attachment_storage.py"
$Patch = Join-Path $Source 'docs/mdk03.02/pz04/student/r3/educational-fault.patch'
Get-FileHash -Algorithm SHA256 "$Copy/tests/test_student_attachment_storage.py"
git -C $Copy apply --check $Patch
git -C $Copy apply $Patch
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:DATABASE_URL = 'sqlite+pysqlite:///:memory:'
Remove-Item Env:APP_ENV -ErrorAction SilentlyContinue
Remove-Item Env:TUTORFLOW_ATTACHMENT_FAULTS -ErrorAction SilentlyContinue
Push-Location $Copy
$env:TUTORFLOW_RELEASE_EVIDENCE = Join-Path $Copy 'fail-evidence'
& $Python -u -B -X dev -W always::ResourceWarning -m pytest -vv -s --tb=short -p no:cacheprovider 'tests/test_student_attachment_storage.py::test_failure_after_open_closes_the_real_file[disconnect]' --basetemp="$Copy/fail-tmp"
$LASTEXITCODE
# Ожидается 1: реальный файл не закрыт до GC; finally стенда освобождает его.
git apply -R $Patch
$env:TUTORFLOW_RELEASE_EVIDENCE = Join-Path $Copy 'pass-evidence'
& $Python -u -B -X dev -W always::ResourceWarning -m pytest -vv -s --tb=short -p no:cacheprovider 'tests/test_student_attachment_storage.py::test_failure_after_open_closes_the_real_file[disconnect]' --basetemp="$Copy/pass-tmp"
$LASTEXITCODE
# Ожидается 0: тот же тест проходит после восстановления close.
Remove-Item Env:TUTORFLOW_RELEASE_EVIDENCE -ErrorAction SilentlyContinue
Pop-Location
```

Сначала убедитесь, что git clone и checkout завершились успешно; при ошибке не продолжайте в исходном каталоге. При необходимости создайте родительский каталог D:\TutorFlow-pz04-defence. Windows SHA-256 теста CRLF: **7123a96d89ca3e96bf3c8c21ff89d8be2becd9d60506e528fc2f190eedc84687**; в Linux/Git LF: **65003c34ddf577fdb2f7c17a13090578f7b20f2d452b6426d68e02537ea9cc72**. Оба представления соответствуют одному Git blob 647b34ebdc6a2dd18c1605ebc4139031fa6e2e5b. Проверить неизменность файла между FAIL и PASS повторным Get-FileHash.

Исторический patch SHA-256: **7a6f6380c10950c5fe7f1d5b2effe44f75ea1b3e36435045fb15f81c26d8f20b**. Локальная резервная bundle сохранена отдельно: SHA-256 **7cd585fdd6fa4592db62a57079897f6019a09917f4667036fe49653bbb9dcfd6**; ей требуется baseline 11f9742. Публиковать bundle или дефектную ветку для выполнения инструкции не нужно. Учебный дефект не является естественной находкой и не входит в n.
