# Р5. Получение рисунка 6

Две части позволяют сохранить читаемость полного вывода. Запустите команды по одной и оставьте на каждом снимке команду, исторический SHA и строку `VERIFY PASS`. Рекомендуемое окно терминала — 110–120 столбцов и 22–26 строк.

```powershell
Set-Location 'D:\TutorFlow-pz04-r5-baseline'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$Python = '.\.venv\Scripts\python.exe'
$Report = 'experiments.password_verify_r5_report'
& $Python -B -m $Report --view conditions
& $Python -B -m $Report --view series
```

- [**Рисунок 6а – Условия и корректность базовой линии.**](evidence/figure-06a.png) Команда `conditions`: условия и параметры Argon2id, 5/5 PASS, три блока и решение по порогу 5%.
- [**Рисунок 6б – Результаты измерения базовой линии.**](evidence/figure-06b.png) Команда `series`: допуск, 20 времён в наносекундах, минимум, медиана, максимум, размах, расчётный ориентир.

Инструмент читает сохранённые файлы и независимо проверяет их согласованность. Ксения Иванова сделала снимки по фактическому выводу терминала. Исходные PNG сохранены побайтово. Размеры, SHA-256 и происхождение указаны в [манифесте дополнительных доказательств](evidence/supplemental-manifest.json).
