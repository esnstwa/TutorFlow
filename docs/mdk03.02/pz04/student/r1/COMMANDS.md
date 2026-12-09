# Команды фактически выполненных прогонов Р1

Переменная `$Python` обозначает существующий CPython 3.12.13 с pytest 8.4.2 и зависимостями из environment.json. Окружение не устанавливается и не копируется в репозиторий. Команды выполняются из корня исследуемого checkout.

```powershell
Set-Location 'D:\TutorFlow-pz04-student'
$env:DATABASE_URL = 'sqlite+pysqlite:///:memory:'
$env:PYTHONDONTWRITEBYTECODE = '1'
& $Python -B -X dev -W always::ResourceWarning -m pytest tests/test_registration_validation.py -q -ra -p no:cacheprovider --basetemp="$Run/pytest-temp"
& $Python -u -B -X dev -W always::ResourceWarning docs/mdk03.02/pz04/student/r1/diagnose_resources.py --out "$Run/resources"
```

Первая команда: exit 0, `33 passed in 0.50s`. Вторая: exit 0, ресурсные утверждения PASS, ResourceWarning=0; сообщение asyncio о медленном шаге задачи рассматривается отдельно в findings.md. `$Run` — новый внешний каталог на диске D:, а не каталог доказательств предыдущего прогона.

В фактическом ресурсном запуске также задано `APP_ENV=test`; наблюдатель самостоятельно задаёт изолированную DATABASE_URL до импорта приложения и временно перенаправляет FILE_STORAGE_PATH. Это не HTTP-сервер. Не используются рабочая БД, файлы пользователя и существующее хранилище.

Исходный вывод сохранён локально вне репозитория. В evidence изменены только персональные пути: CHECKOUT, PYTHON_HOME, PYTHON_ENV и каталоги RUN. Сообщения, числа, результаты и предупреждения сохранены. Повторный запуск требует нового --out; resources.json не перезаписывается.
