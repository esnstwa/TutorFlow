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


def process_descriptors(pid):
    root = Path(f"/proc/{pid}")
    descriptors = {}
    for fd in (root / "fd").iterdir():
        try:
            descriptors[int(fd.name)] = str(fd.readlink())
        except FileNotFoundError:
            # A descriptor can close between enumeration and readlink.
            continue
    stat = (root / "stat").read_text().rsplit(")", 1)[1].split()
    if stat[0] in {"Z", "X"}:
        raise RuntimeError(f"server PID {pid} exited before the observation finished")
    return descriptors, stat


def wait_for_database_release(pid, database, *, timeout=5.0):
    deadline = time.monotonic() + timeout
    while True:
        descriptors, _ = process_descriptors(pid)
        if str(database) not in descriptors.values():
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"PID {pid} still holds {database} after {timeout:g}s")
        time.sleep(min(0.02, remaining))


def snapshot(pid, label, *, released_database=None):
    root = Path(f"/proc/{pid}")
    descriptors, stat = process_descriptors(pid)
    if released_database is not None and str(released_database) in descriptors.values():
        raise RuntimeError(f"PID {pid} holds {released_database} in the final snapshot")
    print(f"\n=== {label} PID={pid} ===", flush=True)
    subprocess.run(["ps", "-p", str(pid), "-o", "pid,nlwp,rss,vsz,time,args"], check=True)
    print("\n".join(line for line in (root / "status").read_text().splitlines()
                    if line.startswith(("Threads:", "VmRSS:", "VmSize:", "VmData:"))))
    print(f"CPU utime={stat[11]} stime={stat[12]} ticks HZ={os.sysconf('SC_CLK_TCK')}")
    print(f"FD count={len(descriptors)}")
    for fd, target in sorted(descriptors.items()):
        print(f"  {fd} -> {target}")
    sys.stdout.flush()
    return descriptors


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

            database = directory / "calendar.sqlite3"
            snapshot(pid, "after startup")
            print(f"R1_REQUEST_BEGIN epoch={time.time():.6f}", flush=True)
            with ThreadPoolExecutor(max_workers=1) as executor:
                response = executor.submit(request, "/api/lessons")
                try:
                    wait_file(directory / "during")
                    descriptors = snapshot(pid, "calendar query before execute")
                    if str(database) not in descriptors.values():
                        raise RuntimeError(f"PID {pid} has no observed descriptor for {database}")
                finally:
                    (directory / "release").touch()
                status, body = response.result(timeout=15)
                assert status == 200 and body["ok"] and body["lessons"]
                print(f"R1_RESPONSE_END epoch={time.time():.6f} HTTP={status} "
                      f"lessons={len(body['lessons'])}", flush=True)
            wait_for_database_release(pid, database)
            print(f"R1_DB_FD_RELEASED epoch={time.time():.6f} PID={pid} database={database}",
                  flush=True)
            snapshot(pid, "after database release, server still running", released_database=database)
        except (OSError, RuntimeError) as error:
            print(f"R1_OBSERVATION_ERROR {error}", file=sys.stderr, flush=True)
            raise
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
