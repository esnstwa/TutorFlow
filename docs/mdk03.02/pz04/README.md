# МДК.03.02 ПЗ №4. Диагностика расписания

Исаков Артём Александрович, С324. Исходная версия: `19112ee3d200e6d5157249bf116adf8e6da719f0`. Границы календаря, владение ресурсами и исходы транзакций описаны в [МДК.01.04 ПЗ №3](../../mdk01.04/pz03/README.md). Исторический профиль — [Quality Gate v1](../pz03/artem/quality-gate-v1.md).

## Прогоны 04.12.2026

Для Р1 в Git-экспорте исходной версии использовались исходные 36 проверок и добавленный файл `scripts/check_schedule_resilience.py`. Тесты выполнялись в изолированном SQLite под CPython 3.12.13 и pytest 8.4.2.

```powershell
python -X dev -X tracemalloc=1 -m pytest tests/test_schedule_pz02.py -q --disable-warnings
python -X dev -X tracemalloc=1 -m scripts.check_schedule_resilience series --repetitions 25
python -m scripts.check_schedule_resilience faults
```

Команда `faults` на исходном продукте выявила расхождение F3. Регрессионный тест до исправления выполнялся в отдельном экспорте с добавленным тестовым файлом. После исправления тот же тест и полный набор прошли на `5fa09148fe4e5668bd9a790a67837f01222b7436`.

```powershell
# До исправления
python -m pytest tests/test_schedule_pz02.py::test_reschedule_rejects_end_outside_datetime_range -q --tb=line --disable-warnings
# После исправления
python -m pytest tests/test_schedule_pz02.py::test_reschedule_rejects_end_outside_datetime_range -q --disable-warnings
python -m pytest -q --disable-warnings
python -X dev -X tracemalloc=1 -m scripts.check_schedule_resilience faults
```

Если окружение ещё не подготовлено, выполните `uv sync --python 3.12 --locked --extra dev` и активируйте `.venv`.

Стенд запускается явно. Он подключает производственные маршруты к одноразовому файлу SQLite и использует штатный `get_db`. Идентичность преподавателя предоставляется тестовой зависимостью. Код стенда находится в `scripts/` вне wheel. Диагностика расширенного контура запускается локально. Регрессия входит в обязательный `pytest -q`.

| Сценарий | Основание | Ожидание |
|---|---|---|
| F1. Отказ получения соединения | FR-07, FR-16, R-SCH-05 и границы БД | HTTP 5xx без успеха, полный снимок `lessons` прежний, checkout = 0 |
| F2. Ошибка после INSERT до commit | FR-16, R-SCH-05 | HTTP 5xx без успеха, полный снимок прежний, checkout = 0 |
| F3. Конец переноса вне диапазона даты | FR-07, FR-16, R-SCH-04, формат отказа A-SCH-16 | 422 и `ok=false`, исходные записи прежние, checkout = 0 |

F3 — естественный дефект ТF-SCH-001, обнаруженный на исходной версии. Сложение начала и длительности выбрасывало `OverflowError` до присваивания полей. Теперь ошибка вычисления окончания проходит через действующую ветку проверки входа и rollback. Внешняя приёмка требует независимого review и CI после разрешения публикации.

Протокол расчёта Р5, оба набора свидетельств и скрипт повторения сохранены в [дополнении к ПЗ №2 от 04.12.2026](../pz02/mills-2026-12-04/README.md).
