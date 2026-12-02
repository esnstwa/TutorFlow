# МДК.01.04 ПЗ №3. Системные ресурсы и границы программного модуля

Исаков Артём Александрович, С324. Проект TutorFlow. Вариант — демо календаря собственного продукта.

База — `f45cf9bfa3141a976692ca6ef5a5eb002363ee26`, слияние [PR #23](https://github.com/esnstwa/TutorFlow/pull/23), тег `0302-pz03-artem-v1`. Контракт и предсказания зафиксированы в `f21deba` до реализации. Точный SHA повторного наблюдения Р1 приведён в отчёте и журнале запуска в локальном архиве `TutorFlow_MDK0104_PZ03_Artem.zip`. Доказательства Р2–Р5 относятся к `5823b80cbb791fb460f7b1eac74afbe6633bb662`.

## Участок

Маршрут `GET /api/lessons` вызывает `app.services.calendar_events`, который соединяет `CalendarEventService`, `SQLAlchemyCalendarEventSource` и прежнюю форму ответа. Контракт источника и сценарий чтения определены в [ADR-002](../pz02/schedule/ADR-002-SCHEDULE-CALENDAR.md) и [модульной карте](../../module-map.md).

## Содержание

| Результат | Материалы |
|---|---|
| Р1 | Протокол процесса, полный strace, фрагмент собственной фазы и рисунки 1–2 в архиве. Стенд — [observe_calendar_process.py](../../../scripts/observe_calendar_process.py). |
| Р2 | [Контракт](contract.md), [передача и приём](../../../scripts/calendar_pipe.py), [кадрирование](../../../app/schedule/calendar_ipc.py), рисунок 3 в архиве. |
| Р3 | [Ожидания](expectations.md), [проверка IPC](../../../scripts/check_calendar_pipe.py), результаты и рисунки 4–5 в архиве. |
| Р4 | [Таблица системных границ](boundaries.md). |
| Р5 | [Ожидания](expectations.md), [тесты](../../../tests/test_calendar_resource.py), рисунок 6 и фактические результаты в архиве. |
| Р6 | [Анализ пяти свойств CR-001 и перечень проверок](cr-001.md). |

[Черновик задачи, PR и чек-лист независимого review](review.md).

## Повторение на Linux

Из корня полной рабочей копии. Нужны Python 3.12, uv, procps, strace и доступ к `/proc` наблюдаемых процессов. Серверный стенд использует локальный порт 8765. Для каждого повтора выбрать новый каталог наблюдения.

```bash
uv sync --locked --extra dev
work=$(mktemp -d)
uv run --locked --no-sync python -m scripts.observe_calendar_process seed "$work/server"
uv run --locked --no-sync python -m scripts.observe_calendar_process observe "$work/server"
uv run --locked --no-sync strace -f -ttt -yy -s 96 \
  -e trace=read,write,close,execve,pipe2 -o "$work/ipc.strace" \
  python -m scripts.check_calendar_pipe
uv run --locked --no-sync python -m pytest -q -s tests/test_calendar_resource.py
```

У наблюдательного сервера синтетический преподаватель и отдельная SQLite с `NullPool`. Прикладной маршрут, штатная зависимость `get_db` и чтение календаря исполняются реально. Условия воссоздают наблюдаемый жизненный цикл, поэтому численные значения ресурсов при новом запуске могут отличаться.

После HTTP-ответа стенд до 5 секунд проверяет ссылки в `/proc/<pid>/fd`. Третий снимок делается после исчезновения ссылки на `calendar.sqlite3`, пока сервер ещё работает. При превышении времени выводится `R1_OBSERVATION_ERROR`, прогон завершается с ошибкой. Закрытие `ScalarResult` происходит внутри адаптера. Файл закрывается при освобождении физического соединения после завершения работы владельца Session в стендовом `NullPool`.
