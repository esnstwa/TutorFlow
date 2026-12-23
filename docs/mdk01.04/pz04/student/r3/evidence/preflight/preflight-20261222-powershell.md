PS C:\Windows\system32> Set-Location 'D:\TutorFlow-pz04-r3-io'
PS D:\TutorFlow-pz04-r3-io> chcp 65001 | Out-Null
PS D:\TutorFlow-pz04-r3-io> [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
PS D:\TutorFlow-pz04-r3-io> $OutputEncoding = [Console]::OutputEncoding
PS D:\TutorFlow-pz04-r3-io> $env:PYTHONUTF8 = '1'
PS D:\TutorFlow-pz04-r3-io> $env:PYTHONIOENCODING = 'utf-8'
PS D:\TutorFlow-pz04-r3-io> $env:APP_ENV = 'test'
PS D:\TutorFlow-pz04-r3-io> $Python = Join-Path $PWD '.venv\Scripts\python.exe'
PS D:\TutorFlow-pz04-r3-io>
PS D:\TutorFlow-pz04-r3-io> & $Python -B -m experiments.attachment_batch_r3_run --check-only --idle-seconds 30
{
  "metadata": {
    "protocol": "r3-io-v1",
    "created_utc": "2026-12-22T11:21:28.144091+00:00",
    "code_commit": "2a2bdfb3694fd89a8802b26484abb7dca743044e",
    "base_commit": "2ac13c7d4fb16df53295237fae0aa2bb69d7982d",
    "expectations_commit": "996faab8b6474038a1e0e48564d9af29315019ed",
    "expectations_blob": "1c0d09b3d180ffc67a5754455f3d1129f91d7f48",
    "python": "3.12.13",
    "os": "Windows-11-10.0.26300-SP0",
    "cpu": {
      "Name": "13th Gen Intel(R) Core(TM) i5-13420H",
      "NumberOfCores": 8,
      "NumberOfLogicalProcessors": 12
    },
    "packages": {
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
    "input_manifest": [
      {
        "index": 0,
        "name": "synthetic-00.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "3ff0338a02359c270684d3a5a730978000c0dec8b20224e6a21520030a97dbb7"
      },
      {
        "index": 1,
        "name": "synthetic-01.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "c16800cdf17e9b3c05553a4976de802ab02ca82f4ab9f0fc00543f21bf44bf1a"
      },
      {
        "index": 2,
        "name": "synthetic-02.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f5cdad0e34356a7663a555c31a26e1feea3fd8856a714214374ecf7f224a1444"
      },
      {
        "index": 3,
        "name": "synthetic-03.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "e36043dcbc70eee1b0c3551c0547528588b80730f03d551404facde4285c2651"
      },
      {
        "index": 4,
        "name": "synthetic-04.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "e64a50920e425a96413b506115c1a506e9b7b2a8face4284833ec66b554e4430"
      },
      {
        "index": 5,
        "name": "synthetic-05.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "13c4277462e6d4bb2cf51b82063fb5a8b6c020d03993cd07ce5e3dbf2c4aef00"
      },
      {
        "index": 6,
        "name": "synthetic-06.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f1677d68ca461dffca30cbf3e20de51ac4e7a515048fba0b38f79d2324180776"
      },
      {
        "index": 7,
        "name": "synthetic-07.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "0e8e0d6b413e954f76a4715d699e4751e63ddfdbe4f625b728e9afc9ac87ddd8"
      },
      {
        "index": 8,
        "name": "synthetic-08.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "00bb8d4cd12ecf0561dc35dd4c564d51b5f01d1ab4b0ca30bc24673c2953441e"
      },
      {
        "index": 9,
        "name": "synthetic-09.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "b28bfb2374c0822d1cd6ea16eec8e893bb824c9a06a5de83babc9654328078cd"
      },
      {
        "index": 10,
        "name": "synthetic-10.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "a3326fc51b79330bd6903c41b07b5cb556f846ddfd8788d567dba6e94418832a"
      },
      {
        "index": 11,
        "name": "synthetic-11.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f98b8e1bbbe33ab7f90949a90d8545dba0644d4e6c1825ca91c4e8223b747514"
      },
      {
        "index": 12,
        "name": "synthetic-12.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "00604375532783d36bda591eb64a87eda9883af29cbf175f06965ad0929c7001"
      },
      {
        "index": 13,
        "name": "synthetic-13.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "96ade9cf59f604a2e2c282db3b56301a3d13ed6f39a6e05ce93dd866c8893125"
      },
      {
        "index": 14,
        "name": "synthetic-14.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "3043bb015f95cb13f4ea009021ce327879079ee7e11d88915a8728e81c4c9569"
      },
      {
        "index": 15,
        "name": "synthetic-15.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "3ab86e9b2450b32471ac60c698b1fd2c7dcc0cb9571f00c17567bc59a233d26d"
      },
      {
        "index": 16,
        "name": "synthetic-16.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "06f05ac423fd5cc42756201b4ba66df910c5e18bee7cab89f4800a1897f18df1"
      },
      {
        "index": 17,
        "name": "synthetic-17.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "e8cb06da9072bc4f61fa88c96ee8f8ef4e9e6002d29ecfb6ba8d2601f40dbabc"
      },
      {
        "index": 18,
        "name": "synthetic-18.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "46f2505a11adf48eb9dcffcf7a241af45278f052892bcf0129d2c1219b034271"
      },
      {
        "index": 19,
        "name": "synthetic-19.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "2cd9cb802bd0dba237c31b04334a2a3104ea51d01d518ec60080de74b3ae153c"
      },
      {
        "index": 20,
        "name": "synthetic-20.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f9a8bf954b620f3d089a499e7db18d37de398ee3aba0fc3e388e0c02df8a376d"
      },
      {
        "index": 21,
        "name": "synthetic-21.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "8d5a5bddcc4d12970c14f8a341fa49ad4b478e0b6c39b7da2a45385800effb00"
      },
      {
        "index": 22,
        "name": "synthetic-22.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "5363ca361a74c3e1026e44c7765c2b4b274a2aedd956d722b016cd0bfc8f740d"
      },
      {
        "index": 23,
        "name": "synthetic-23.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "2b288ea290a9fcd8f8c39ee6a4142188b0d2e78f7c41e888f6eba244fcb0dd2f"
      },
      {
        "index": 24,
        "name": "synthetic-24.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "0ed919ce71d0aaa25c9f1e2bf6937ca78adaa300b0363ffd40b3792a390c5d99"
      },
      {
        "index": 25,
        "name": "synthetic-25.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "74558367429b427b191481ffc03398a62adaa63f07d2a674187247bb0e9659cc"
      },
      {
        "index": 26,
        "name": "synthetic-26.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "48d8a4f35aac6c251c0b894a87adf3b588fb4b2e58ee9c598a67da498cd43f2b"
      },
      {
        "index": 27,
        "name": "synthetic-27.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f37cd0a8c1c0b420a883bba4344fd028890e75258eb1b095ae95489dfef0ba65"
      },
      {
        "index": 28,
        "name": "synthetic-28.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "d5059dbbd81df74100d3047c4490f1f4d54462c41c34226f6c06f288997ad62a"
      },
      {
        "index": 29,
        "name": "synthetic-29.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "3111898a45a5b9eab7072044527d5ceff9426de1d18f78685285c974359a7333"
      },
      {
        "index": 30,
        "name": "synthetic-30.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "695074856e17b80d392aa3f3958dee4460ddc88679fe4fde006c06ca7adc1934"
      },
      {
        "index": 31,
        "name": "synthetic-31.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "1fe2a8b21213559aa08d5414ef0f514847a0befd25af7c652862f0a8b3983e1d"
      },
      {
        "index": 32,
        "name": "synthetic-32.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "a0696806a220d8ee5e44947c8f46cb843c90933fa6f9e9ae97010000bf8557e7"
      },
      {
        "index": 33,
        "name": "synthetic-33.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "bfd37e788cfe79770ae8c792e3518710f4beb2c2a769e36358c9dcd64b44cc07"
      },
      {
        "index": 34,
        "name": "synthetic-34.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "cae3249175e8628646477f995627c59adf85c91ebbe71894571cdbc85db47dfb"
      },
      {
        "index": 35,
        "name": "synthetic-35.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "cfee8521de8685b35f6a0769fb4d651486546ad07cfaab3e4687bfbdce7df924"
      },
      {
        "index": 36,
        "name": "synthetic-36.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "b69e0c49ad3013d010495422346d4658080df4b6425427947e425d6b70a3fd3c"
      },
      {
        "index": 37,
        "name": "synthetic-37.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "b5c91c3bb8f2ad6fc17d380359486201b94f84f8ba5b8e6fdb70ec0a340f4d02"
      },
      {
        "index": 38,
        "name": "synthetic-38.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "8c6f6caac7dd3abc62fef1e4ff8b302996ab2c5154be3e2ebde485dbb1bc3d9f"
      },
      {
        "index": 39,
        "name": "synthetic-39.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "85a006b6b90bff4e5dc12a9c67d9bac88380d7491fa3c369b0342fcea1bbab8a"
      }
    ],
    "input_sha256": "1294fc34d82c67a42d27a7db9a536d8980ac5458222d9beb683a933d7c5f9fcf",
    "file_count": 40,
    "total_bytes": 10485760,
    "expected_results": [
      {
        "index": 0,
        "name": "synthetic-00.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "3ff0338a02359c270684d3a5a730978000c0dec8b20224e6a21520030a97dbb7",
        "previewable": false
      },
      {
        "index": 1,
        "name": "synthetic-01.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "c16800cdf17e9b3c05553a4976de802ab02ca82f4ab9f0fc00543f21bf44bf1a",
        "previewable": false
      },
      {
        "index": 2,
        "name": "synthetic-02.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f5cdad0e34356a7663a555c31a26e1feea3fd8856a714214374ecf7f224a1444",
        "previewable": false
      },
      {
        "index": 3,
        "name": "synthetic-03.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "e36043dcbc70eee1b0c3551c0547528588b80730f03d551404facde4285c2651",
        "previewable": false
      },
      {
        "index": 4,
        "name": "synthetic-04.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "e64a50920e425a96413b506115c1a506e9b7b2a8face4284833ec66b554e4430",
        "previewable": false
      },
      {
        "index": 5,
        "name": "synthetic-05.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "13c4277462e6d4bb2cf51b82063fb5a8b6c020d03993cd07ce5e3dbf2c4aef00",
        "previewable": false
      },
      {
        "index": 6,
        "name": "synthetic-06.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f1677d68ca461dffca30cbf3e20de51ac4e7a515048fba0b38f79d2324180776",
        "previewable": false
      },
      {
        "index": 7,
        "name": "synthetic-07.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "0e8e0d6b413e954f76a4715d699e4751e63ddfdbe4f625b728e9afc9ac87ddd8",
        "previewable": false
      },
      {
        "index": 8,
        "name": "synthetic-08.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "00bb8d4cd12ecf0561dc35dd4c564d51b5f01d1ab4b0ca30bc24673c2953441e",
        "previewable": false
      },
      {
        "index": 9,
        "name": "synthetic-09.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "b28bfb2374c0822d1cd6ea16eec8e893bb824c9a06a5de83babc9654328078cd",
        "previewable": false
      },
      {
        "index": 10,
        "name": "synthetic-10.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "a3326fc51b79330bd6903c41b07b5cb556f846ddfd8788d567dba6e94418832a",
        "previewable": false
      },
      {
        "index": 11,
        "name": "synthetic-11.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f98b8e1bbbe33ab7f90949a90d8545dba0644d4e6c1825ca91c4e8223b747514",
        "previewable": false
      },
      {
        "index": 12,
        "name": "synthetic-12.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "00604375532783d36bda591eb64a87eda9883af29cbf175f06965ad0929c7001",
        "previewable": false
      },
      {
        "index": 13,
        "name": "synthetic-13.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "96ade9cf59f604a2e2c282db3b56301a3d13ed6f39a6e05ce93dd866c8893125",
        "previewable": false
      },
      {
        "index": 14,
        "name": "synthetic-14.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "3043bb015f95cb13f4ea009021ce327879079ee7e11d88915a8728e81c4c9569",
        "previewable": false
      },
      {
        "index": 15,
        "name": "synthetic-15.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "3ab86e9b2450b32471ac60c698b1fd2c7dcc0cb9571f00c17567bc59a233d26d",
        "previewable": false
      },
      {
        "index": 16,
        "name": "synthetic-16.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "06f05ac423fd5cc42756201b4ba66df910c5e18bee7cab89f4800a1897f18df1",
        "previewable": false
      },
      {
        "index": 17,
        "name": "synthetic-17.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "e8cb06da9072bc4f61fa88c96ee8f8ef4e9e6002d29ecfb6ba8d2601f40dbabc",
        "previewable": false
      },
      {
        "index": 18,
        "name": "synthetic-18.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "46f2505a11adf48eb9dcffcf7a241af45278f052892bcf0129d2c1219b034271",
        "previewable": false
      },
      {
        "index": 19,
        "name": "synthetic-19.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "2cd9cb802bd0dba237c31b04334a2a3104ea51d01d518ec60080de74b3ae153c",
        "previewable": false
      },
      {
        "index": 20,
        "name": "synthetic-20.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f9a8bf954b620f3d089a499e7db18d37de398ee3aba0fc3e388e0c02df8a376d",
        "previewable": false
      },
      {
        "index": 21,
        "name": "synthetic-21.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "8d5a5bddcc4d12970c14f8a341fa49ad4b478e0b6c39b7da2a45385800effb00",
        "previewable": false
      },
      {
        "index": 22,
        "name": "synthetic-22.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "5363ca361a74c3e1026e44c7765c2b4b274a2aedd956d722b016cd0bfc8f740d",
        "previewable": false
      },
      {
        "index": 23,
        "name": "synthetic-23.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "2b288ea290a9fcd8f8c39ee6a4142188b0d2e78f7c41e888f6eba244fcb0dd2f",
        "previewable": false
      },
      {
        "index": 24,
        "name": "synthetic-24.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "0ed919ce71d0aaa25c9f1e2bf6937ca78adaa300b0363ffd40b3792a390c5d99",
        "previewable": false
      },
      {
        "index": 25,
        "name": "synthetic-25.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "74558367429b427b191481ffc03398a62adaa63f07d2a674187247bb0e9659cc",
        "previewable": false
      },
      {
        "index": 26,
        "name": "synthetic-26.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "48d8a4f35aac6c251c0b894a87adf3b588fb4b2e58ee9c598a67da498cd43f2b",
        "previewable": false
      },
      {
        "index": 27,
        "name": "synthetic-27.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "f37cd0a8c1c0b420a883bba4344fd028890e75258eb1b095ae95489dfef0ba65",
        "previewable": false
      },
      {
        "index": 28,
        "name": "synthetic-28.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "d5059dbbd81df74100d3047c4490f1f4d54462c41c34226f6c06f288997ad62a",
        "previewable": false
      },
      {
        "index": 29,
        "name": "synthetic-29.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "3111898a45a5b9eab7072044527d5ceff9426de1d18f78685285c974359a7333",
        "previewable": false
      },
      {
        "index": 30,
        "name": "synthetic-30.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "695074856e17b80d392aa3f3958dee4460ddc88679fe4fde006c06ca7adc1934",
        "previewable": false
      },
      {
        "index": 31,
        "name": "synthetic-31.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "1fe2a8b21213559aa08d5414ef0f514847a0befd25af7c652862f0a8b3983e1d",
        "previewable": false
      },
      {
        "index": 32,
        "name": "synthetic-32.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "a0696806a220d8ee5e44947c8f46cb843c90933fa6f9e9ae97010000bf8557e7",
        "previewable": false
      },
      {
        "index": 33,
        "name": "synthetic-33.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "bfd37e788cfe79770ae8c792e3518710f4beb2c2a769e36358c9dcd64b44cc07",
        "previewable": false
      },
      {
        "index": 34,
        "name": "synthetic-34.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "cae3249175e8628646477f995627c59adf85c91ebbe71894571cdbc85db47dfb",
        "previewable": false
      },
      {
        "index": 35,
        "name": "synthetic-35.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "cfee8521de8685b35f6a0769fb4d651486546ad07cfaab3e4687bfbdce7df924",
        "previewable": false
      },
      {
        "index": 36,
        "name": "synthetic-36.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "b69e0c49ad3013d010495422346d4658080df4b6425427947e425d6b70a3fd3c",
        "previewable": false
      },
      {
        "index": 37,
        "name": "synthetic-37.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "b5c91c3bb8f2ad6fc17d380359486201b94f84f8ba5b8e6fdb70ec0a340f4d02",
        "previewable": false
      },
      {
        "index": 38,
        "name": "synthetic-38.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "8c6f6caac7dd3abc62fef1e4ff8b302996ab2c5154be3e2ebde485dbb1bc3d9f",
        "previewable": false
      },
      {
        "index": 39,
        "name": "synthetic-39.bin",
        "mime": "application/octet-stream",
        "size": 262144,
        "sha256": "85a006b6b90bff4e5dc12a9c67d9bac88380d7491fa3c369b0342fcea1bbab8a",
        "previewable": false
      }
    ],
    "blocks_per_file": 4,
    "block_bytes": 65536,
    "delay_s": 0.025,
    "idle_seconds": 30,
    "cpu_max": 5.0,
    "disk_bytes_s_max": 1048576,
    "ram_min": 1073741824,
    "free_space_min": 1073741824,
    "wait_limit_s": 120.0,
    "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "main_rounds": 5,
    "warmup_min": 2,
    "warmup_max": 6,
    "warmup_change": 0.05,
    "cache": "enabled, buffered writes; no forced eviction or fsync",
    "errors": []
  },
  "admission": {
    "status": "READY",
    "checks": 2,
    "elapsed_s": 66.67200000002049,
    "state": {
      "utc": "2026-12-22T11:22:35.041595+00:00",
      "ram_bytes": 7083511808,
      "free_bytes": 209407156224,
      "ac_online": true,
      "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e",
      "initial_resources": {
        "utc": "2026-12-22T11:22:04.315947+00:00",
        "ram_bytes": 7061471232,
        "free_bytes": 209407156224,
        "ac_online": true,
        "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e"
      },
      "cpu_percent": 1.920875206716699,
      "disk_bytes_s": 4317.4651151457165,
      "disk_interval_s": 30.3585545,
      "disk_raw_start": {
        "DiskReadBytesPersec": 280062711808,
        "DiskWriteBytesPersec": 140769040896,
        "Timestamp_PerfTime": 7547191489342,
        "Frequency_PerfTime": 10000000
      },
      "disk_raw_end": {
        "DiskReadBytesPersec": 280062842880,
        "DiskWriteBytesPersec": 140769040896,
        "Timestamp_PerfTime": 7547495074887,
        "Frequency_PerfTime": 10000000
      }
    },
    "reasons": []
  },
  "checks": [
    {
      "event": "probe_started",
      "utc": "2026-12-22T11:21:28.364808+00:00",
      "check": 1,
      "sample_seconds": 30
    },
    {
      "event": "probe_result",
      "utc": "2026-12-22T11:22:04.276942+00:00",
      "status": "BUSY",
      "checks": 1,
      "elapsed_s": 35.90599999995902,
      "state": {
        "utc": "2026-12-22T11:22:04.276942+00:00",
        "ram_bytes": 7063191552,
        "free_bytes": 209407156224,
        "ac_online": true,
        "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e",
        "initial_resources": {
          "utc": "2026-12-22T11:21:28.422811+00:00",
          "ram_bytes": 6787948544,
          "free_bytes": 209407156224,
          "ac_online": true,
          "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e"
        },
        "cpu_percent": 5.648322927254245,
        "disk_bytes_s": 0.0,
        "disk_interval_s": 30.3592785,
        "disk_raw_start": {
          "DiskReadBytesPersec": 280062711808,
          "DiskWriteBytesPersec": 140769040896,
          "Timestamp_PerfTime": 7546883802577,
          "Frequency_PerfTime": 10000000
        },
        "disk_raw_end": {
          "DiskReadBytesPersec": 280062711808,
          "DiskWriteBytesPersec": 140769040896,
          "Timestamp_PerfTime": 7547187395362,
          "Frequency_PerfTime": 10000000
        }
      },
      "reasons": []
    },
    {
      "event": "probe_started",
      "utc": "2026-12-22T11:22:04.276942+00:00",
      "check": 2,
      "sample_seconds": 30
    },
    {
      "event": "probe_result",
      "utc": "2026-12-22T11:22:35.041595+00:00",
      "status": "READY",
      "checks": 2,
      "elapsed_s": 66.67200000002049,
      "state": {
        "utc": "2026-12-22T11:22:35.041595+00:00",
        "ram_bytes": 7083511808,
        "free_bytes": 209407156224,
        "ac_online": true,
        "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e",
        "initial_resources": {
          "utc": "2026-12-22T11:22:04.315947+00:00",
          "ram_bytes": 7061471232,
          "free_bytes": 209407156224,
          "ac_online": true,
          "power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e"
        },
        "cpu_percent": 1.920875206716699,
        "disk_bytes_s": 4317.4651151457165,
        "disk_interval_s": 30.3585545,
        "disk_raw_start": {
          "DiskReadBytesPersec": 280062711808,
          "DiskWriteBytesPersec": 140769040896,
          "Timestamp_PerfTime": 7547191489342,
          "Frequency_PerfTime": 10000000
        },
        "disk_raw_end": {
          "DiskReadBytesPersec": 280062842880,
          "DiskWriteBytesPersec": 140769040896,
          "Timestamp_PerfTime": 7547495074887,
          "Frequency_PerfTime": 10000000
        }
      },
      "reasons": []
    }
  ],
  "ready": true
}
PS D:\TutorFlow-pz04-r3-io> if ($LASTEXITCODE -ne 0) { throw 'Допуск не пройден' }
PS D:\TutorFlow-pz04-r3-io> git rev-parse HEAD
2a2bdfb3694fd89a8802b26484abb7dca743044e
PS D:\TutorFlow-pz04-r3-io> $Run = Join-Path 'D:\TutorFlow-pz04-r3-runs' (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
PS D:\TutorFlow-pz04-r3-io> & $Python -B -m experiments.attachment_batch_r3_run --out $Run --idle-seconds 5
{
  "status": "COMPLETED",
  "started_utc": "2026-12-22T11:22:49.780430+00:00",
  "finished_utc": "2026-12-22T11:30:31.554424+00:00",
  "storage_empty": true
}
PS D:\TutorFlow-pz04-r3-io> if ($LASTEXITCODE -ne 0) { throw "Сессия остановлена; журналы: $Run" }
PS D:\TutorFlow-pz04-r3-io> $Run
D:\TutorFlow-pz04-r3-runs\20261222-142247-534
PS D:\TutorFlow-pz04-r3-io> Get-ChildItem -Path $Run -Recurse


    Каталог: D:\TutorFlow-pz04-r3-runs\20261222-142247-534


Mode                 LastWriteTime         Length Name
----                 -------------         ------ ----
d-----        22.12.2026     14:30                storage
-a----        22.12.2026     14:30          85396 admission.jsonl
-a----        22.12.2026     14:22          21825 conditions.json
-a----        22.12.2026     14:23          48154 correctness.jsonl
-a----        22.12.2026     14:22           8235 input-manifest.json
-a----        22.12.2026     14:30         240756 main.jsonl
-a----        22.12.2026     14:30            166 status.json
-a----        22.12.2026     14:30            887 summary.csv
-a----        22.12.2026     14:30           3899 summary.json
-a----        22.12.2026     14:25          96297 warmup.jsonl


PS D:\TutorFlow-pz04-r3-io>