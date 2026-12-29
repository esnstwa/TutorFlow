# Р5. Проверка готовности

Окружение — CPython 3.12.13 и зависимости из `uv.lock`.

```powershell
$env:PYTHONUTF8 = '1'
$env:DATABASE_URL = 'sqlite+pysqlite:///:memory:'
Remove-Item Env:APP_ENV -ErrorAction SilentlyContinue
& .\.venv\Scripts\python.exe -B -m pytest -q -rs -p no:cacheprovider tests/test_auth_module_contract.py
& .\.venv\Scripts\python.exe -B -m pytest --noconftest -q -rs -p no:cacheprovider tests/test_password_verify_r5.py
```

Исторические контрактные тесты — **7 passed**, одно предупреждение Starlette о связке TestClient/httpx. Проверены обычный, граничный и ошибочный ввод, подмена в потребителе, общий 401 и отсутствие сессии при повреждённом хэше.

Целевые тесты — **16 passed**. Встроенный синтетический хэш проверен настоящим верификатором вне таймера. На контролируемых данных проверены границы одного вызова, порядок и остановки серии, медианы прогревов, статистика, привязка предварительного допуска, ограничение повторных проб, отказ до записи при пересечении путей и junction. Эти проверки не формируют официальную серию Р5.
