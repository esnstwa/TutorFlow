"""Run the sandbox acceptance probes against the private runner service."""
import sys
from concurrent.futures import ThreadPoolExecutor

from app.core.config import settings
from app.programming.grading import HttpRunner

ISOLATION = """import os, resource, socket, sys
assert sys.version_info[:2] == (3, 12)
assert os.geteuid() == 65534
assert not {'DATABASE_URL', 'PROGRAMMING_REDIS_URL', 'DOCKER_HOST'} & os.environ.keys()
assert not any(os.path.exists(p) for p in ['/app/app/main.py', '/var/run/docker.sock', '/host'])
try:
    with open('/protected-file', 'w'):
        pass
except OSError:
    pass
else:
    raise AssertionError('root file system is writable')

with socket.socket() as sock:
    sock.settimeout(0.5)
    assert sock.connect_ex(('127.0.0.1', 5432)) != 0
assert all(name == 'lo' for _, name in socket.if_nameindex())

for fd in range(3, 20):
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise AssertionError('inherited descriptor')

assert resource.getrlimit(resource.RLIMIT_NPROC)[0] <= 16
try:
    with open('/tmp/quota', 'wb') as file:
        file.write(b'x' * (2 * 1024 * 1024))
except OSError:
    pass
else:
    raise AssertionError('file size limit did not apply')
assert input() == 'isolated-input'
print('isolated')
"""

PROCESS_LIMIT = """import errno, os
try:
    child = os.fork()
except OSError as error:
    assert error.errno == errno.EPERM
else:
    if child == 0:
        os._exit(0)
    os.waitpid(child, 0)
    raise AssertionError('process creation was allowed')
print('limited')
"""

PROBES = [
    ("stdin/stdout", "print(sum(map(int, input().split())))", "2 3", "accepted", "5\n"),
    ("syntax", "def (", "", "syntax_error", None),
    ("exception", "raise ValueError()", "", "runtime_error", None),
    ("program exit", "import os; os._exit(67)", "", "runtime_error", None),
    ("memory", "bytearray(200 * 1024 * 1024)", "", "memory_limit_exceeded", None),
    ("output", "print('x' * 100000)", "", "output_limit_exceeded", "x" * 65_536),
    ("cpu", "while True: pass", "", "time_limit_exceeded", None),
    ("wall", "import time; time.sleep(20)", "", "time_limit_exceeded", None),
    ("isolation", ISOLATION, "isolated-input", "accepted", "isolated\n"),
    ("process count", PROCESS_LIMIT, "", "accepted", "limited\n"),
]


def main():
    runner = HttpRunner(sys.argv[1] if len(sys.argv) > 1 else settings.programming_runner_url)
    for name, source, stdin, expected, stdout in PROBES:
        result = runner.run(source, stdin)
        assert result.status == expected, (name, result.status, result.exit_code)
        if stdout is not None:
            assert result.stdout == stdout, name
        print(name, result.status, result.elapsed_ms, flush=True)

    def echo(number):
        return HttpRunner(runner.url.removesuffix("/execute")).run("print(input())", str(number))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(echo, range(2)))
    assert [(result.status, result.stdout) for result in results] == [
        ("accepted", "0\n"), ("accepted", "1\n"),
    ]
    print("parallel: accepted", flush=True)


if __name__ == "__main__":
    main()
