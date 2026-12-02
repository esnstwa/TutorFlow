"""Observe a real TutorFlow server with isolated SQLite and a controlled SQL pause."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.request import urlopen


def server(directory):
    import uvicorn
    from sqlalchemy import create_engine, event
    from sqlalchemy.pool import NullPool

    os.environ["APP_ENV"] = "development"
    os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{directory / 'calendar.sqlite3'}"

    from app.core.auth import get_current_teacher
    from app.core.database import SessionLocal, engine
    from app.main import app
    from app.models import User

    # Auth is held constant so the calendar query itself opens the observed file.
    app.dependency_overrides[get_current_teacher] = lambda: User(id=1, role="teacher")
    observed_engine = create_engine(engine.url, poolclass=NullPool)
    SessionLocal.configure(bind=observed_engine)

    @event.listens_for(observed_engine, "before_cursor_execute")
    def pause_calendar_query(_conn, _cursor, statement, _params, _context, _many):
        if "FROM lessons" in statement and not (directory / "during").exists():
            print("R1_SQL_CALENDAR_BEFORE_EXECUTE", flush=True)
            (directory / "during").touch()
            wait_file(directory / "release")

    (directory / "pid").write_text(str(os.getpid()))
    uvicorn.run(app, host="127.0.0.1", port=8765, loop="asyncio", http="h11")


def wait_file(path):
    deadline = time.monotonic() + 15
    while not path.exists():
        if time.monotonic() >= deadline:
            raise TimeoutError(path.name)
        time.sleep(0.02)


def snapshot(pid, label):
    print(f"\n=== {label} PID={pid} ===", flush=True)
    subprocess.run(["ps", "-p", str(pid), "-o", "pid,nlwp,rss,vsz,time,args"], check=True)
    root = Path(f"/proc/{pid}")
    print("\n".join(line for line in (root / "status").read_text().splitlines()
                    if line.startswith(("Threads:", "VmRSS:", "VmSize:", "VmData:"))))
    stat = (root / "stat").read_text().rsplit(")", 1)[1].split()
    print(f"CPU utime={stat[11]} stime={stat[12]} ticks HZ={os.sysconf('SC_CLK_TCK')}")
    descriptors = sorted((root / "fd").iterdir(), key=lambda path: int(path.name))
    print(f"FD count={len(descriptors)}")
    for fd in descriptors:
        print(f"  {fd.name} -> {fd.readlink()}")
    sys.stdout.flush()


def request(path):
    with urlopen(f"http://127.0.0.1:8765{path}", timeout=15) as result:
        return result.status, json.load(result)


def seed(directory):
    from app.core.database import Base, SessionLocal, engine
    from app.seed import seed_dev_data
    import app.students.models  # noqa: F401 — register invitation metadata.

    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed_dev_data(db)
    engine.dispose()


def observe(directory):
    with (directory / "server.log").open("w") as log:
        trace = subprocess.Popen(
            ["strace", "-f", "-ttt", "-T", "-yy", "-s", "96",
             "-o", str(directory / "server.strace"), sys.executable,
             "-m", "scripts.observe_calendar_process", "server", str(directory)],
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
        pid = None
        try:
            wait_file(directory / "pid")
            pid = int((directory / "pid").read_text())
            deadline = time.monotonic() + 15
            while True:
                try:
                    assert request("/health") == (200, {"status": "ok"})
                    break
                except OSError:
                    if time.monotonic() >= deadline or trace.poll() is not None:
                        raise
                    time.sleep(0.04)

            snapshot(pid, "after startup")
            print(f"R1_REQUEST_BEGIN epoch={time.time():.6f}", flush=True)
            with ThreadPoolExecutor(max_workers=1) as executor:
                response = executor.submit(request, "/api/lessons")
                try:
                    wait_file(directory / "during")
                    snapshot(pid, "calendar query before execute")
                finally:
                    (directory / "release").touch()
                status, body = response.result(timeout=15)
                assert status == 200 and body["ok"] and body["lessons"]
                print(f"R1_RESPONSE_END epoch={time.time():.6f} HTTP={status} "
                      f"lessons={len(body['lessons'])}", flush=True)
            snapshot(pid, "after response, server still running")
        finally:
            try:
                if pid is not None and trace.poll() is None:
                    os.kill(pid, signal.SIGINT)
                trace.wait(timeout=10)
            except (subprocess.TimeoutExpired, ProcessLookupError):
                if trace.poll() is None:
                    os.killpg(trace.pid, signal.SIGKILL)
                trace.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["observe", "server", "seed"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    directory = args.directory.resolve()
    if args.mode == "seed":
        directory.mkdir()
        os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{directory / 'calendar.sqlite3'}"
        seed(directory)
    elif args.mode == "server":
        server(directory)
    else:
        observe(directory)


if __name__ == "__main__":
    main()
