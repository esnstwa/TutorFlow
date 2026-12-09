# Механизм отказов и воспроизведение

Автор: Ксения Иванова. Р2, МДК.03.02 ПР №4. Исследуемое приложение: `11f9742cd610e4b7565afe169afbc2399ef452fa`; новый незакоммиченный тест фиксируется контрольной суммой в evidence/environment.json и manifest.json. [Ожидания](EXPECTATIONS.md) записаны до прогонов, их хэш проверяется тестом при каждом явном включении.

## Минимальное переиспользование

Код: [tests/test_student_attachment_faults_pz04.py](../../../../../tests/test_student_attachment_faults_pz04.py). Из существующего tests/test_student_attachment_storage.py импортированы storage_case и watch_file. Файловая функция и прежние тесты не изменены. watch_file возвращает прежнюю обёртку над реальным файловым объектом, сбрасывающую буфер записи; код write/close не продублирован. Из Р1 импортируется только функция наблюдения ресурсов, main не вызывается, материалы Р1 не меняются.

О1 добавляет точечную обёртку Path.open: PermissionError только для собственного staging и режима xb. Отмечается факт достижения точки и выбрасывания исключения. О2 использует управляемый async-источник: отдаёт abc, проверяет открытый исходный объект, позицию 3 и отдельным чтением реальные байты staging; затем выбрасывает ClientDisconnect. Это тестовые условия, не отказ реального ACL или сетевой пакет TCP.

Перед каждым случаем создаются preserved.bin с синтетическими байтами и связанная строка FileResource. До/после сравниваются байты/хэш и снимок всех FileResource. События SQLAlchemy фиксируют запросы и получение соединений только во время файлового вызова; контрольные SQL-запросы стенда идут вне этой фазы. После проверки завершается уборка собственной записи и пользователя тестом. Сохранность файла оценивается до уборки временной тестовой среды. Две исходные строки FileResource предоставляет прежняя изолированная seed-фикстура; в журнале поэтому 3 строки, а не 1.

## Включение и поставка

По умолчанию оба теста SKIPPED: нет TUTORFLOW_ATTACHMENT_FAULTS=1. Факт проверен отдельно: 2 skipped, exit 0. monkeypatch и события устанавливаются только внутри явно включённого теста и снимаются fixture/finally. Приложение не читает этот флаг и не содержит механизма отказов. pyproject.toml включает в wheel только app*; новый tests-файл и docs не входят в пакет приложения. Новых зависимостей, runtime-флагов приложения и изменений CI нет. Сборка wheel в рамках этого результата не выполнялась; исключение из поставки проверено по конфигурации упаковки.

## Команды

Из корня нового рабочего дерева, существующий Python с версиями evidence/environment.json:

```powershell
Set-Location 'D:\TutorFlow-pz04-student'
$Python = 'D:\TutorFlow-student-attachment-r45\.venv\Scripts\python.exe'
$env:APP_ENV = 'test'
$env:DATABASE_URL = 'sqlite+pysqlite:///:memory:'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:TUTORFLOW_ATTACHMENT_FAULTS = '1'
$Run = Join-Path 'D:\TutorFlow-pz04-r2-user-runs' (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
New-Item -ItemType Directory -Path $Run -ErrorAction Stop | Out-Null
$env:TUTORFLOW_ATTACHMENT_FAULT_OUTPUT = $Run
& $Python -u -B -X dev -W always::ResourceWarning -m pytest -vv -s -ra -p no:cacheprovider 'tests/test_student_attachment_faults_pz04.py::test_attachment_fault[O2]' --basetemp="$Run/tmp" 2>&1 | Tee-Object "$Run/console.txt"
```

Для О1 выбрать узел [O1] вместо [O2] и новый $Run. Для обоих случаев можно передать весь tests/test_student_attachment_faults_pz04.py с флагом 1: каждый пишет собственный O1.json/O2.json. Уже существующий JSON не перезаписывается. По окончании убрать флаг и выходной путь:

```powershell
Remove-Item Env:TUTORFLOW_ATTACHMENT_FAULTS -ErrorAction SilentlyContinue
Remove-Item Env:TUTORFLOW_ATTACHMENT_FAULT_OUTPUT -ErrorAction SilentlyContinue
```

Фактические команды первоначальных запусков (включая отдельную проверку выключенного механизма), exit code и время — в [commands.json](evidence/commands.json). Строки с заменителями путей в этом файле описывают оригинальные запуски; для самостоятельного выполнения используется приведённый PowerShell-блок.

## Рисунок 2

Рекомендуется О2. На снимке должны читаться команда и явный флаг включения, строка CASE (ClientDisconnect, triggered=True, written_before_fault=3, bytes_hex=616263), REACTION (тот же первичный объект, HTTP_EXECUTED=False), DATA (сохранность и хэш), FILES (1 открыт / 1 закрыт, staging=False, final=False, остаётся preserved.bin), DB (неизменность и checked_out=0), RESOURCES и RESULT PASS либо фактический FAIL. Значения нового PID/HANDLE/времени могут отличаться. Не подменять показатели и не скрывать предупреждения.

PYTHONIOENCODING задаёт читаемую UTF-8 выдачу дочернего процесса. Tee-Object в Windows PowerShell может сохранить журнал как UTF-16; это не меняет эксперимент. Сам PNG автор делает самостоятельно. В рамках подготовки Р2 снимок не создавался.
