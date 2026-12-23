PS C:\Windows\system32> Set-Location 'D:\TutorFlow-pz04-r2-cpu'
PS D:\TutorFlow-pz04-r2-cpu> chcp 65001 | Out-Null
PS D:\TutorFlow-pz04-r2-cpu> [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
PS D:\TutorFlow-pz04-r2-cpu> $OutputEncoding = [Console]::OutputEncoding
PS D:\TutorFlow-pz04-r2-cpu> $env:PYTHONUTF8 = '1'
PS D:\TutorFlow-pz04-r2-cpu> $env:PYTHONIOENCODING = 'utf-8'
PS D:\TutorFlow-pz04-r2-cpu> $Python = Join-Path $PWD '.venv\Scripts\python.exe'
PS D:\TutorFlow-pz04-r2-cpu>
PS D:\TutorFlow-pz04-r2-cpu> & $Python -B -m experiments.password_batch_r2 --check-only --idle-seconds 30
{
  "metadata": {
    "protocol": "r2-cpu-v2",
    "created_utc": "2026-12-21T13:51:15.414726+00:00",
    "code_commit": "e9d49c847ca4bc234c2d7824bdc70e17e7b0cae2",
    "base_commit": "ca02219b456e01b8a233285e0b0eb95743c803a7",
    "expectations_commit": "b4a4415c92b0c107238763f1971d9b780eb24a1b",
    "python": "3.12.13",
    "expectations_blob": "5dbd1835ce8b9840b4b6c223f8cfd88c64fab2d6",
    "expectations_commit_in_history": true,
    "os": "Windows-11-10.0.26300-SP0",
    "cpu": {
      "Name": "13th Gen Intel(R) Core(TM) i5-13420H",
      "NumberOfCores": 8,
      "NumberOfLogicalProcessors": 12,
      "TotalPhysicalMemory": 16890716160
    },
    "dependencies": {
      "argon2-cffi": "25.1.0",
      "argon2-cffi-bindings": "26.1.0",
      "pytest": "8.4.2"
    },
    "installed_packages": {
      "Jinja2": "3.1.6",
      "Mako": "1.4.3",
      "MarkupSafe": "3.0.4",
      "PyYAML": "6.0.3",
      "Pygments": "2.21.0",
      "SQLAlchemy": "2.1.4",
      "alembic": "1.20.0",
      "amqp": "5.4.2",
      "annotated-doc": "0.0.5",
      "annotated-types": "0.8.0",
      "anyio": "4.15.1",
      "argon2-cffi": "25.1.0",
      "argon2-cffi-bindings": "26.1.0",
      "billiard": "4.3.2",
      "celery": "5.7.0",
      "certifi": "2026.7.22",
      "cffi": "2.1.1",
      "click": "8.5.0",
      "click-didyoumean": "0.3.1",
      "click-plugins": "1.1.1.2",
      "click-repl": "0.4.1",
      "colorama": "0.4.6",
      "coverage": "7.16.2",
      "dnspython": "2.9.0",
      "email-validator": "2.3.0",
      "fastapi": "0.143.2",
      "h11": "0.16.0",
      "httpcore": "1.0.9",
      "httptools": "0.9.0",
      "httpx": "0.28.1",
      "idna": "3.20",
      "iniconfig": "2.3.1",
      "kombu": "5.7.0",
      "opentelemetry-api": "1.45.1",
      "packaging": "26.3",
      "pillow": "13.0.0",
      "pluggy": "1.7.0",
      "prompt_toolkit": "3.0.53",
      "psycopg": "3.3.6",
      "psycopg-binary": "3.3.6",
      "pycparser": "3.11",
      "pydantic": "2.14.1",
      "pydantic-settings": "2.16.0",
      "pydantic_core": "2.50.1",
      "pypdf": "6.21.2",
      "pytest": "8.4.2",
      "pytest-cov": "7.1.0",
      "python-dateutil": "2.9.0.post0",
      "python-dotenv": "1.2.4",
      "redis": "8.2.0",
      "six": "1.17.0",
      "starlette": "1.8.0",
      "typing-inspection": "0.4.4",
      "typing_extensions": "4.16.0",
      "tzdata": "2026.5",
      "tzlocal": "5.4.5",
      "uvicorn": "0.54.0",
      "vine": "5.1.0",
      "watchfiles": "1.3.0",
      "wcwidth": "0.9.6",
      "websockets": "17.2"
    },
    "lock_sha256": "60714e01654d5e038526d4e47bcbf14f3ef8b6f3dbb4e564e554cb539260c806",
    "expectations_sha256": "1eaa9a8e2db17b2afaf405b0877fd20889a9c85407f9075400625cbf47f6e3bc",
    "input_sha256": "6170b8398ebb4f18bd170cedab4426a428de4c3448ddd532896eb3c7abdb6491",
    "records": 288,
    "heavy": 96,
    "true": 48,
    "distribution": {
      "parallel-1": {
        "records_per_block": [
          288
        ],
        "heavy_per_block": [
          96
        ]
      },
      "parallel-2": {
        "records_per_block": [
          144,
          144
        ],
        "heavy_per_block": [
          48,
          48
        ]
      },
      "parallel-4": {
        "records_per_block": [
          72,
          72,
          72,
          72
        ],
        "heavy_per_block": [
          24,
          24,
          24,
          24
        ]
      },
      "parallel-8": {
        "records_per_block": [
          36,
          36,
          36,
          36,
          36,
          36,
          36,
          36
        ],
        "heavy_per_block": [
          12,
          12,
          12,
          12,
          12,
          12,
          12,
          12
        ]
      },
      "parallel-12": {
        "records_per_block": [
          24,
          24,
          24,
          24,
          24,
          24,
          24,
          24,
          24,
          24,
          24,
          24
        ],
        "heavy_per_block": [
          8,
          8,
          8,
          8,
          8,
          8,
          8,
          8,
          8,
          8,
          8,
          8
        ]
      }
    },
    "idle_seconds": 30,
    "minimum_ram_bytes": 3221225472,
    "max_background_cpu_percent": 5.0,
    "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "cpu_wait_limit_s": 120.0,
    "minimum_warmups": 2,
    "maximum_warmups": 6,
    "warmup_relative_change": 0.05,
    "main_repeats": 6,
    "clock": "time.perf_counter_ns",
    "clock_resolution_s": 1e-07,
    "errors": []
  },
  "probe": {
    "utc": "2026-12-21T13:51:15.520125+00:00",
    "ac_online": true,
    "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "ram_bytes": 8330821632,
    "background_cpu_percent": 2.4774383894481056
  },
  "admission_checks": [
    {
      "event": "probe_started",
      "check": 1,
      "utc": "2026-12-21T13:51:15.520125+00:00",
      "elapsed_s": 0.0,
      "sample_seconds": 30
    },
    {
      "event": "probe_result",
      "check": 1,
      "utc": "2026-12-21T13:51:45.625095+00:00",
      "elapsed_s": 30.108999999938533,
      "status": "READY",
      "state": {
        "utc": "2026-12-21T13:51:15.520125+00:00",
        "ac_online": true,
        "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e",
        "ram_bytes": 8330821632,
        "background_cpu_percent": 2.4774383894481056
      },
      "reasons": []
    }
  ],
  "ready": true,
  "reasons": []
}
PS D:\TutorFlow-pz04-r2-cpu> if ($LASTEXITCODE -ne 0) { throw 'Допуск не пройден' }
PS D:\TutorFlow-pz04-r2-cpu> git rev-parse HEAD
e9d49c847ca4bc234c2d7824bdc70e17e7b0cae2
PS D:\TutorFlow-pz04-r2-cpu> $Run = Join-Path 'D:\TutorFlow-pz04-r2-runs' (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
PS D:\TutorFlow-pz04-r2-cpu> & $Python -B -m experiments.password_batch_r2 --out $Run --idle-seconds 5
{
  "status": "COMPLETED",
  "started_utc": "2026-12-21T13:52:04.127561+00:00",
  "finished_utc": "2026-12-21T13:59:29.929855+00:00"
}
PS D:\TutorFlow-pz04-r2-cpu> if ($LASTEXITCODE -ne 0) { throw "Сессия остановлена; журналы: $Run" }
PS D:\TutorFlow-pz04-r2-cpu> $Run
D:\TutorFlow-pz04-r2-runs\20261221-165202-030
PS D:\TutorFlow-pz04-r2-cpu> Get-ChildItem -Path $Run -Recurse


    Каталог: D:\TutorFlow-pz04-r2-runs\20261221-165202-030


Mode                 LastWriteTime         Length Name
----                 -------------         ------ ----
-a----        21.12.2026     16:59          49795 admission.jsonl
-a----        21.12.2026     16:52           4442 conditions.json
-a----        21.12.2026     16:52          19087 correctness.jsonl
-a----        21.12.2026     16:59         114291 main.jsonl
-a----        21.12.2026     16:59            140 status.json
-a----        21.12.2026     16:59           1959 summary.csv
-a----        21.12.2026     16:59           4819 summary.json
-a----        21.12.2026     16:54          38144 warmup.jsonl