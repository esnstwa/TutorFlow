# Воспроизведение Р3 на Windows

Это инструкция для отдельного повторного запуска, не результат и не требование повторять завершённые опыты. Исходные ожидания менять нельзя. Нужны уже установленные Process Explorer/Monitor и Python 3.12.13; новых зависимостей нет.

## Внешний каталог

Из корня отдельной копии на `6b35db3065c3f2f217896fe81483ece75e46387e`, с активированным имеющимся Python:

```powershell
python --version
git rev-parse HEAD
$repo = (Get-Location).Path
$stand = Join-Path $env:TEMP ('tutorflow-r3-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stand -ErrorAction Stop | Out-Null
Copy-Item docs/mdk01.04/pz03/student/r3/observe_ipc.py,docs/mdk01.04/pz03/student/r3/EXPECTATIONS.md -Destination $stand
$env:TUTORFLOW_R3_REPO = $repo
$env:TUTORFLOW_R3_STAND = $stand
@'
import os, json, hashlib, subprocess, sys
from pathlib import Path
repo = Path(os.environ['TUTORFLOW_R3_REPO'])
stand = Path(os.environ['TUTORFLOW_R3_STAND'])
sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()
assert sha == '6b35db3065c3f2f217896fe81483ece75e46387e'
assert sys.version_info[:2] == (3, 12)
config = {'repo': str(repo), 'commit': sha,
          'module_sha256': hashlib.sha256((repo/'scripts/student_attachment_ipc.py').read_bytes()).hexdigest()}
(stand/'preparation.json').write_text(json.dumps(config), encoding='utf-8')
'@ | python -X utf8 -
```

Стенд — точная копия исторического; preparation.json содержит настройки нового запуска и не публикуется. Byte-SHA исходника зависит от LF/CRLF checkout: historical SHA в условиях оригинала сохранён, повторный запуск вычисляет свой для той же закреплённой ревизии.

## Запуск и готовность

Три раза выполнить отдельно: A — writer, B — reader, C — duplicate; каждый раз новый каталог.

```powershell
$scenario = 'writer' # Для B: reader; для C: duplicate.
$run = Join-Path $stand ('runs\' + $scenario + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
python -X utf8 -u "$stand\observe_ipc.py" --scenario $scenario --out $run
```

После ready и RUN_DIR во втором окне задать путь именно текущего опыта:

```powershell
$run = '<RUN_DIR текущего запуска>'
$sender = Get-Content "$run\sender-ready.json" -Raw | ConvertFrom-Json
$receiver = Get-Content "$run\receiver-ready.json" -Raw | ConvertFrom-Json
$sender | ConvertTo-Json -Depth 6
$receiver | ConvertTo-Json -Depth 6
Get-Process -Id $sender.pid,$receiver.pid | Select-Object Id,ProcessName
```

Не использовать встроенную `$PID` для PID стороны. В Process Explorer: View → Show Lower Pane, Lower Pane View → Handles; столбцы Handle, Type, Name, Access, Decoded Access. Выбрать sender.pid и writer.handle_hex, затем receiver.pid и reader.handle_hex. Для C дополнительно extra_writer. Не путать системный HANDLE с CRT fd. Имя может отсутствовать: не придумывать его. Оба процесса доступны до закрытия writer.

## Захват и рисунок 4

1. Process Monitor: остановить захват Ctrl+E, сохранить нужную прежнюю трассу. Ctrl+L: только два Include по PID sender/receiver (OR). При записи не ограничивать Path/Operation. При таких PID-фильтрах допустим Drop Filtered Events, чтобы не сохранять другие процессы. Ctrl+X очистить новую сессию; Ctrl+E начать.
2. В PowerShell №2 запустить обмен:

```powershell
New-Item -ItemType File -Path "$run\start" -ErrorAction Stop | Out-Null
```

3. Дождаться двух received и two-frames-confirmed. Сделать отдельные снимки writer и reader с PID/HANDLE/Access (4а, 4б). Не превышать 900 с на инструментальную паузу.
4. После сценарного закрытия остановить захват. Сохранить **All events** в trace-full.pml и полный CSV всех сохранённых событий двух PID в trace-full.csv. Не перезаписывать его узким фрагментом.
5. Уже после остановки применить Path is `\Device\NamedPipe`, если именно так он фактически отображается, и Operation is ReadFile / WriteFile / CloseFile. Сверить с PID, готовностью и размерами кадров: общий безымянный Path не уникален. Экспортировать trace-pipe.csv; сделать снимок 4в. Полная трасса сохраняет также QueryNameInformationFile и Path с завершающим разделителем.
6. Если захват прерывался — зафиксировать перерывы, не выдавать его за непрерывный. Начальная загрузка Python прошла до ready; сохраняющаяся активность маркеров и журналов относится к стенду.

## Закрытия и рисунок 5

A после двух кадров:

```powershell
New-Item -ItemType File -Path "$run\close-writer" -ErrorAction Stop | Out-Null
```

Зафиксировать реальный receiver-eof, reader_closed, child_exit. Это закрытие последнего конца записи, а не принудительное завершение процесса.

B после двух кадров и waiting-close-reader:

```powershell
New-Item -ItemType File -Path "$run\close-reader" -ErrorAction Stop | Out-Null
```

Получатель выходит из with stdin. После завершения ребёнка отправитель делает одну дополнительную попытку записи. Зафиксировать реальный WriteFailure и cause/errno/winerror, соответствующие строки Procmon. Не требовать именно BrokenPipeError: в исходном опыте был OSError(22).

C после двух кадров:

```powershell
New-Item -ItemType File -Path "$run\close-writer" -ErrorAction Stop | Out-Null
Start-Sleep -Seconds 2
Get-Content "$run\sender-events.jsonl" | ForEach-Object { $_ | ConvertFrom-Json } | Select-Object -Last 2 | ConvertTo-Json -Depth 6
Test-Path "$run\receiver-result.json"
Get-Process -Id $sender.pid,$receiver.pid | Select-Object Id,ProcessName
```

Снять **до close-last** дополнительный writer и reader в Process Explorer, два PowerShell с живыми PID, состоянием after-primary-close и отсутствием результата/EOF. Затем:

```powershell
New-Item -ItemType File -Path "$run\close-last" -ErrorAction Stop | Out-Null
```

Дождаться завершения и снять результат. Рисунки 5а/5б/5в соответствуют трём сценариям; дополнительные подтверждения C сохраняются отдельно. Нельзя судить о времени EOF по Time of Day начатого ранее блокирующего ReadFile: нужен журнал завершения/receiver-eof и сведения события. Длительность пауз не является производительностью.

## Сохранение и публикация

Ожидания не менять. Факты писать в новый observations.md отдельно. Хранить conditions, ready, оба журнала, result, полные PML/CSV, фрагмент и оригинальные PNG в одном уникальном каталоге запуска. При experiment-error сохранить материалы, но не считать опыт завершённым.

PML/оригинальные PNG остаются локально. Для публичной копии CSV заменить приватные пути/имя аккаунта/SID/данные тома в каждом поле, не удаляя строки и не меняя PID, HANDLE, время событий и параметры I/O. Проверить равенство количества/порядка строк и принадлежность фрагмента полному экспорту. Полные CSV сжать в ZIP; снимки обрезать обычным способом без генерации и изменения показаний. Записать размеры/SHA-256 оригиналов и копий, точные операции преобразования. Образец — текущий artifact-manifest.json.
