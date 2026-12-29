# Р5. Базовая линия одиночной проверки пароля

Автор — Ксения Иванова. [Issue №63](https://github.com/esnstwa/TutorFlow/issues/63). База — `ca6cd21a202d1157764fa8aa98099fd2cadb6cd3`.

## Источники и область

- В МДК.01.04 ПР №2 выделен `Argon2PasswordVerifier.verify` — штатная реализация контракта `PasswordVerifier` для `AUTH-LOGIN-01`. Правильный пароль даёт `True`, неверный или пустой пароль и пустой либо непригодный хэш дают `False`. HTTP-потребитель возвращает общий 401 и не выдаёт сессию при отказе. В профиле «Хранение и обработка данных» поставлен вопрос о влиянии параметров Argon2 на задержку. [Контракт и профиль](https://github.com/esnstwa/TutorFlow/blob/a252c5c00b92005a15b8c9fcc74d5fcbd8c7caf8/docs/mdk01.04/pz02/CONTRACT.md) · [ADR-002](https://github.com/esnstwa/TutorFlow/blob/a252c5c00b92005a15b8c9fcc74d5fcbd8c7caf8/docs/mdk01.04/pz02/ADR-002.md)
- [Выделение модуля](https://github.com/esnstwa/TutorFlow/commit/9a25e754fd6824e39fa0f7bb0b5f6d0081e85c44) → `0104-pz02-ivanova-v1` (`a252c5c00b92005a15b8c9fcc74d5fcbd8c7caf8`) → `0104-pz03-ivanova-v1` (`11f9742cd610e4b7565afe169afbc2399ef452fa`) → актуальная база. На трёх последних SHA байты `app/auth/passwords.py`, `app/core/security.py` и `tests/test_auth_module_contract.py` совпадают. Исторический тест использует `Password123` и создаёт новую соль. Р5 закрепляет соль только для воспроизводимости синтетического входа. [Контрактные тесты ПР №2](https://github.com/esnstwa/TutorFlow/blob/a252c5c00b92005a15b8c9fcc74d5fcbd8c7caf8/tests/test_auth_module_contract.py)
- Верификатор непосредственно не получает и не освобождает внешние ресурсы. В МДК.01.04 ПР №3 для такого исследования выделили модуль приёма вложений. В Р2 ПР №4 другой объект измерения — полный вызов обработки пакета с несколькими процессами. Р5 измеряет задержку одного легитимного вызова `verify` без пула. [Профиль ПР №3](https://github.com/esnstwa/TutorFlow/blob/11f9742cd610e4b7565afe169afbc2399ef452fa/docs/mdk01.04/pz03/student/SYSTEM-COMPLEXITY-PROFILE.md) · [Результаты Р2](../r2/RESULTS.md)

В `verify` параметры Argon2 читаются из PHC. Конфигурация конструктора `PasswordHasher` не переопределяет поле `p` сохранённого хэша. В репозитории Р5 закреплён только синтетический хэш `p=4`. Используются argon2-cffi 25.1.0, bindings 26.1.0 и CFFI 2.1.1. Производственная конфигурация авторизации сохраняется. [Стенд](../../../../../experiments/password_verify_r5.py) · [Вход](INPUT-MANIFEST.json) · [Гипотеза](EXPECTATIONS.md) · [Условия](CONDITIONS.md) · [Проверки](CHECKS.md)

## Запуск PowerShell

Рабочая директория `D:\TutorFlow-pz04-r5-baseline`. Используйте подготовленную `.venv` с CPython 3.12.13. Для повторной установки вне этой среды используйте `uv sync --locked --extra dev --python 3.12.13`. Подключите питание, установите схему Balanced, закройте фоновые приложения и сохраните положение ноутбука на время серии. Каталог `$Run` заранее не создавайте. Введите фактические ручные условия.

```powershell
Set-Location 'D:\TutorFlow-pz04-r5-baseline'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$Python = '.\.venv\Scripts\python.exe'
& $Python -VV
$PowerMode = Read-Host 'Подрежим питания Windows'
$Position = Read-Host 'Положение ноутбука'
$Cooling = Read-Host 'Условия охлаждения'
$Run = Join-Path 'D:\' ("TutorFlow-pz04-r5-baseline-{0}" -f (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
& $Python -B -m experiments.password_verify_r5 --out $Run --windows-power-mode $PowerMode --laptop-position $Position --cooling $Cooling
$LASTEXITCODE
```

Один запуск сохраняет 30-секундный предварительный допуск, отдельные 5-секундные пробы и серию. После отказа сохраните журнал. Повторный запуск требует нового имени каталога.

| Файл | Содержимое |
|---|---|
| `conditions.json`, `input.json` | Версия, параметры, среда, ручные условия, SHA-256 и закреплённый вход |
| `preliminary.json`, `admission.jsonl` | Отдельный предварительный допуск, все пробы и накопленное ожидание |
| `operations.jsonl` | Порядок проверок, время каждого прогрева и основного вызова в нс, медианы прогревочных блоков и статусы |
| `summary.json` | Статистика полной основной серии |
| `status.json`, `artifact-manifest.json` | Итог сессии и SHA-256 исходных файлов |

Основа будущего рисунка 6 — вывод по сохранённому запуску: исходный SHA, параметры PHC, допуск, прогревы, 20 времён, статусы и статистика. Материалы подготовки содержат только протокол и функциональные проверки.

## Выполненная базовая линия

[Результаты](RESULTS.md) · [Первичные файлы сессии](evidence/baseline) · [Манифест и независимый пересчёт](VERIFICATION.json) · [Рисунок 6](FIGURE-06.md)

Исторический SHA сессии — `ed7bf025c2bf31d27ac4a5f0eccfd8370b1e640e`. Представления для рисунка читают сохранённый архив и не запускают верификатор паролей.

[Рисунок 6а](evidence/figure-06a.png) · [Рисунок 6б](evidence/figure-06b.png) · [Исходный протокол PowerShell](evidence/powershell-transcript.md) · [Итоговая комплектность](COMPLETENESS.md)
