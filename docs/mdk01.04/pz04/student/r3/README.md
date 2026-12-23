# Р3: инструментарий и результаты I/O-bound эксперимента

Ксения Иванова, МДК.01.04 ПР №4. [Issue №59](https://github.com/esnstwa/TutorFlow/issues/59).
База 2ac13c7d4fb16df53295237fae0aa2bb69d7982d, ветка feature/0104-pz04-r3-io.
Р2 не включён. Сессия 20261222-142247-534 успешно завершена на
2a2bdfb3694fd89a8802b26484abb7dca743044e. Утверждённые рисунки 3а/3б
включены в комплект; материалы подготовлены к независимому review.

- [CONDITIONS.md](CONDITIONS.md) — протокол и ограничения.
- [EXPECTATIONS.md](EXPECTATIONS.md) — отдельный коммит до серий:
  996faab8b6474038a1e0e48564d9af29315019ed, blob 1c0d09b3d180ffc67a5754455f3d1129f91d7f48.
- [INPUT-MANIFEST.json](INPUT-MANIFEST.json) — фиксированный синтетический набор.
- [CHECKS.md](CHECKS.md) — проверка реализации и текущие условия допуска.
- [REVIEW-FIXES.md](REVIEW-FIXES.md) — устранение пяти замечаний, исторический допуск и применимость серии.
- [PREFLIGHT-VERIFICATION.json](PREFLIGHT-VERIFICATION.json), [исходный вывод](evidence/preflight/preflight-20261222-powershell.md), [манифест](evidence/preflight-manifest.json).
- [RESULTS.md](RESULTS.md) — условия, все серии, расчёты и ограничения.
- [VERIFICATION.json](VERIFICATION.json) — итог независимого пересчёта.
- [Девять первичных файлов](evidence/sessions/20261222-142247-534),
  [манифест SHA-256](evidence/session-manifest.json) — побайтовые копии с происхождением.
- [report_results.py](report_results.py) — чтение и независимый пересчёт без измерений.
- [FIGURE-03.md](FIGURE-03.md) — команды для самостоятельных снимков 3а/3б.
- [Рисунок 3а](evidence/figure-03a.png), [рисунок 3б](evidence/figure-03b.png),
  [манифест](evidence/figures-manifest.json) — утверждённое представление сохранённой сессии.
- [COMPLETENESS.md](COMPLETENESS.md) — итоговая матрица требований Р3 и навигация review.
- [Обе версии](../../../../../experiments/attachment_batch_r3.py),
  [измерительный инструмент](../../../../../experiments/attachment_batch_r3_run.py),
  [тесты](../../../../../tests/test_attachment_batch_r3.py).

Реальное сохранение файла сочетается с искусственным ожиданием входных блоков.
Производственная функция не меняется. Стенд не является HTTP-сервером или
измерителем физической скорости накопителя. Объект — собственный модуль
ученической части; учебный источник явно обозначается в отчёте.

## Подготовка и допуск

Текущий инструментарий — r3-io-v2 (проверка пути до любой записи и общий
выбор цели для обеих команд). Историческая серия остаётся r3-io-v1 на 2a2bdfb…;
её данные и рисунки не переиздавались как измерения исправленной версии.

Подключить питание, оставить Balanced и неизменный режим Windows/охлаждения.
Дождаться завершения фоновых обновлений, закрыть лишние программы и
синхронизации, проверить общую дисковую активность в Resource Monitor.
Не отключать защиту ОС. Обеспечить ≥1 ГиБ RAM и ≥1 ГиБ свободного места D:.
Чистое дерево и CPython 3.12.13 обязательны; не запускать сервер, тесты,
другие измерения или профилировщик параллельно с серией.

```powershell
Set-Location 'D:\TutorFlow-pz04-r3-io'
chcp 65001 | Out-Null
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:APP_ENV = 'test'
$Python = Join-Path $PWD '.venv\Scripts\python.exe'
$Run = Join-Path 'D:\TutorFlow-pz04-r3-runs' (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
& $Python -B -m experiments.attachment_batch_r3_run --check-only --target-path $Run --idle-seconds 30
if ($LASTEXITCODE -ne 0) { throw 'Допуск не пройден; серию не запускать' }
```

Нужны ready=true и exit 0. Пробы CPU/диска повторяются до ограниченного
бюджета 120 с; остальные нарушения не повторяются. JSON check-only содержит
все пробы — его можно сохранить через Tee-Object вне checkout. Набор входа
при этом генерируется, но сохранения вложений не выполняются.

## Команда воспроизведения измерительного протокола

Команда сохранена для воспроизводимости. При оформлении результатов повторные
измерения не выполняются; будущий запуск — только после отдельного разрешения
и успешного допуска:

```powershell
git rev-parse HEAD
& $Python -B -m experiments.attachment_batch_r3_run --out $Run --idle-seconds 5
if ($LASTEXITCODE -ne 0) { throw "Сессия не завершена; журналы: $Run" }
```

Использовать тот же $Run, который проверялся в check-only. Не создавать
каталог заранее. Инструмент проверяет непересечение всего --out с настроенным
хранилищем до первой записи, затем создаёт новый каталог и out/storage,
который становится единственным хранилищем этого процесса. Весь пакет
использует одну неизменяемую настройку; после join и проверки файлы удаляются.
Не использовать рабочее хранилище, HTTP, БД или настоящие пользовательские данные.

Файлы сессии: conditions.json, input-manifest.json, correctness.jsonl,
warmup.jsonl, main.jsonl, admission.jsonl, status.json; только при COMPLETED —
summary.json и summary.csv. Неудачи сохраняются отдельно, без сравнительного
итога. Каждый журнал несёт session_id и канонический digest условий.
Вызов, прерванный аварийным завершением процесса, может иметь только started;
он не является полной серией. Остатки storage при ошибке уборки сохраняются.

Независимый пересчёт опубликованной сессии без измерений и записи:

```powershell
$Session = 'docs/mdk01.04/pz04/student/r3/evidence/sessions/20261222-142247-534'
& $Python -B docs/mdk01.04/pz04/student/r3/report_results.py --session $Session --view calculations
```

## Тесты и будущий рисунок 3

```powershell
& $Python -B -m pytest --noconftest tests/test_attachment_batch_r3.py tests/test_attachment_batch_r3_report.py tests/test_attachment_batch_r3_review.py -q -rs -p no:cacheprovider
```

Тесты реального модуля используют маленькие синтетические файлы и delay=0;
измерительная логика проверяется на подставленных часах и результатах. Эти
данные не публикуются как измерения производительности.

Рисунок 3 по сохранённой серии должен показывать команду чтения и SHA измерения,
Windows/Python/оборудование, N/размер/общий объём, искусственные 25 мс на блок,
режим кэша, варианты k, исходные времена и итог min/median/max/D/S/E/файлов/с/
МиБ/с, число прогревов, статус COMPLETED. При необходимости разделить снимок
на условия/серии и расчёты; читать сохранённые результаты, не повторять ради
снимка измерения. Рисунки 3а/3б уже получены, утверждены и сохранены —
см. [FIGURE-03.md](FIGURE-03.md); повторно создавать их не требуется.
