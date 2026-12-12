# Проверка модуля программных заданий

База изменений — `origin/main` на `4e00f828a6948fe71f7f3072860140d200862790`. Проверки выполнены 8 декабря 2026 года в отдельном worktree `feature/programming-homework`. Стенд использовал PostgreSQL 16, Redis 7, две реплики Celery Worker, Python 3.12.16 в песочнице и gVisor `release-20261207.0` в отдельном тестовом Docker-демоне на Linux/WSL2.

## Браузер

На локальном стенде через Microsoft Edge проверены вход в два кабинета, импорт JSON, загрузка текстового файла, добавление и удаление теста, выдача задачи, проверка подсветки и автоотступа, загрузка файлов `.py` и обновление результатов без перезагрузки. В режиме примеров результат составил 1 из 1. Полное частичное решение получило 2 из 3 и 66 баллов, причём скрытый вход отсутствовал в ученическом интерфейсе. Преподаватель вернул работу, ученик пересдал её и получил 3 из 3 и 100 баллов, преподаватель принял работу. Сохранение исправленных тестов создало версию 2, а результат остался привязан к версии 1. Дедлайн сохранил московское время.

## Изолированное исполнение

Скрипт [проверки runner](../scripts/check_programming_runner.py) отправлял программы через реальный HTTP-контракт на gVisor. Проверены stdin/stdout, синтаксис, необработанное исключение, ненулевое завершение, CPU, время ожидания, память, объём вывода, запрет создания дочернего процесса и два одновременных запуска. Программа выполнялась под UID 65534. Проверки подтвердили read-only rootfs, ограничение файла, отсутствие унаследованных дескрипторов, доступа к переменным приложения, исходникам, сокету Docker и сети приложения.

## Очередь и отказоустойчивость

- При остановленном Redis две одновременные отправки получили HTTP 202 и остались в PostgreSQL. После запуска Redis воркеры завершили обе проверки. Повторная публикация завершённой задачи не запустила проверку повторно.
- Оба воркера были остановлены SIGKILL во время проверки. Для ускорения испытания срок аренды одной попытки выставлен в прошлое на тестовой БД. После запуска воркеров попытка завершилась со второго запуска.
- При остановленном runner выполнены три запуска, записана системная ошибка с пустым баллом, сдача для ручной проверки отсутствовала.

- При штатной остановке диспетчер и runner завершились с кодом 0. После проверок тестовый стенд остановлен.

## PostgreSQL и Quality Gate

- `alembic upgrade head`, одна вершина `71bddc7796a2`, `alembic current` и `alembic check` прошли на PostgreSQL. Отдельная миграция заполненной БД сохранила обычное задание, получателя, статус сдачи и исходный ответ.
- Полный pytest на Windows — 749 прошли, 5 пропущены из-за ограничений окружения на symlink и отсутствия Linux procfs. Предупреждение Starlette относится к существующему TestClient.
- JavaScript — 45 тестов Node, 6 проверок fetch сессии, синтаксис нового скрипта.
- Ruff, compileall, положительная и отрицательная проверка SHA компонента прошли. Проверка покрытия расписания — 37 тестов прошли.
- Wheel собран с новыми файлами и проверен вне checkout и в другом Git-репозитории. Временный checkout позволил включить новые файлы в сборку, которая читает индекс Git.

## Известные ограничения

- Для запуска требуется Linux Docker Engine с настроенным `runsc`. Публичный запуск отключён. Проверки относятся к локальному стенду и проверенной версии gVisor.
- Первая версия поддерживает stdin/stdout, Python 3.12 и однопоточное выполнение. Для результата фиксируются длительность, размер вывода, код завершения и идентификатор образа при выходе. Пиковое потребление памяти и суммарное время CPU отдельно не сохраняются.
- Возврат к работе после смерти воркера происходит по истечении аренды. Лимиты и максимальная одновременность описаны в [инструкции запуска](programming-homework.md).

## Изменённые файлы

| Область | Файлы |
| --- | --- |
| Программные задания | `app/programming/__init__.py`, `grading.py`, `http.py`, `models.py`, `queue.py`, `router.py`, `schemas.py`, `service.py` |
| Существующие маршруты и модели | `app/core/config.py`, `app/homework/schemas.py`, `app/homework/service.py`, `app/main.py`, `app/models.py`, `app/student/assignments.py`, `app/web/router.py` |
| JavaScript и CSS | `app/web/static/css/homework.css`, `app/web/static/js/homework.js`, `app/web/static/js/programming.js`, `app/web/static/js/student-assignments.js` |
| Шаблоны | `app/web/templates/components/homework_modal.html`, `programming_fields.html`, `programming_history.html`, `programming_student.html`, `app/web/templates/pages/assignment.html`, `student_homework.html`, `submission.html`, `app/web/templates/student_layout.html`, `app/web/templates/teacher_layout.html` |
| Очередь и данные | `.env.example`, `docker-compose.yml`, `pyproject.toml`, `uv.lock`, `migrations/env.py`, `migrations/versions/71bddc7796a2_programming_homework.py` |
| Runner | `runner/Dockerfile`, `runner/Sandbox.Dockerfile`, `runner/gateway.py`, `runner/launch.py` |
| Тесты | `tests/test_programming_homework.py`, `scripts/check_programming_runner.py` |
| Документация и примеры | `README.md`, `docs/architecture.md`, `docs/programming-homework.md`, `docs/programming-verification.md`, `docs/adr/006-programming-isolation.md`, `docs/examples/programming/partial.py`, `docs/examples/programming/sum-tests.json`, `docs/examples/programming/sum.py` |
