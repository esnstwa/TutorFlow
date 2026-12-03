# МДК.03.02 ПЗ №4. Диагностика расписания

Исаков Артём Александрович, С324. Исходная версия: `9e45692f8832ff0a2d9e64965cce370c187a838e`. Границы календаря, владение ресурсами и исходы транзакций описаны в [МДК.01.04 ПЗ №3](../../mdk01.04/pz03/README.md). Исторический профиль — [Quality Gate v1](../pz03/artem/quality-gate-v1.md).

## Воспроизведение

```powershell
uv sync --python 3.12 --locked --extra dev
uv run --locked --no-sync python -X dev -X tracemalloc=5 -m pytest tests/test_schedule_pz02.py -q
uv run --locked --no-sync python -X dev -X tracemalloc=5 -m scripts.check_schedule_resilience series --repetitions 25
uv run --locked --no-sync python -X dev -X tracemalloc=5 -m scripts.check_schedule_resilience faults
uv run --locked --no-sync python -m pytest tests/test_schedule_pz02.py::test_reschedule_rejects_end_outside_datetime_range -q
```

Стенд запускается явно. Он подключает производственные маршруты к одноразовому файлу SQLite и использует штатный `get_db`. Идентичность преподавателя предоставляется тестовой зависимостью. Код стенда находится в `scripts/` вне wheel. Диагностика расширенного контура запускается локально. Регрессия входит в обязательный `pytest -q`.

| Сценарий | Основание | Ожидание |
|---|---|---|
| F1. Отказ получения соединения | FR-07, FR-16, R-SCH-05 и границы БД | HTTP 5xx без успеха, полный снимок `lessons` прежний, checkout = 0 |
| F2. Ошибка после INSERT до commit | FR-16, R-SCH-05 | HTTP 5xx без успеха, полный снимок прежний, checkout = 0 |
| F3. Конец переноса вне диапазона даты | FR-07, FR-16, R-SCH-04, формат отказа A-SCH-16 | 422 и `ok=false`, исходные записи прежние, checkout = 0 |

F3 — естественный дефект ТF-SCH-001, обнаруженный на исходной версии. Сложение начала и длительности выбрасывало `OverflowError` до присваивания полей. Теперь ошибка вычисления окончания проходит через действующую ветку проверки входа и rollback. Внешняя приёмка требует независимого review и CI после разрешения публикации.
