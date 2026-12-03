# Р4 — метрики и воспроизведение

Зафиксированная версия — `9e45692f8832ff0a2d9e64965cce370c187a838e`. Исходные `rules.md`, `metrics.py`, `results.json`, `console-output.txt` включены без изменений. Правило, формулы и ограничения — в rules.md; полная ручная сверка assignment_row — в JSON/консольном выводе.

| Функция | n₁ | n₂ | N₁ | N₂ | V | D | E | B | CC |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| assignment_row | 3 | 5 | 3 | 6 | 27 | 1,8 | 48,6 | 0,009 | 6 |
| workspace_context | 4 | 5 | 5 | 8 | 41,209 | 3,2 | 131,869 | 0,013736 | 15 |

CC=15 определяется в том числе семью comprehension и тремя фильтрами; без них альтернативный подсчёт даёт 5. Это основание рассмотреть комбинации ветвей, не порог или доказательство ошибки. Низкие значения Холстеда отражают узкое AST-правило Radon и не доказывают простоту бизнес-логики.

Скрипт намеренно требует исторический HEAD. Поэтому из корня публикационной копии воспроизведение выполняется в отдельной временной копии, без переключения рабочей ветки. Нужны Git, uvx и PowerShell:

```powershell
$source = $PWD.Path
$target = Join-Path ([IO.Path]::GetTempPath()) ('tutorflow-r4-' + [guid]::NewGuid().ToString('N'))
git clone --quiet --no-checkout https://github.com/esnstwa/TutorFlow.git $target
git -C $target checkout --detach 9e45692f8832ff0a2d9e64965cce370c187a838e
$destination = Join-Path $target 'docs/mdk03.02/pz03/ksenia/r4'
New-Item -ItemType Directory -Path $destination -Force | Out-Null
Copy-Item (Join-Path $source 'docs/mdk03.02/pz03/ksenia/r4/*') $destination
Push-Location $target
uvx --python 3.13.7 --from radon==6.0.1 python docs/mdk03.02/pz03/ksenia/r4/metrics.py --details
Pop-Location
```

Сохранённые результаты не перезаписываются. Команда не импортирует приложение и не требует его зависимостей. Вывод подходит для снимка №3; факт наличия самого снимка этим документом не утверждается.
