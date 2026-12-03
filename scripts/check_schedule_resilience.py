"""Run opt-in schedule diagnostics against a disposable SQLite database."""
import argparse
import ctypes
import faulthandler
import gc
import logging
import platform
import sys
import threading
import tracemalloc
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import OperationalError, TimeoutError
from sqlalchemy.orm import Session, sessionmaker

from app.students import models as student_models
from app.core import database
from app.core.auth import get_current_teacher
from app.models import Lesson, Student, User
from app.web.router import router


def sample(label, engine):
    gc.collect()
    current, peak = tracemalloc.get_traced_memory()
    handles = "n/a"
    if sys.platform == "win32":
        count = ctypes.c_ulong()
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.GetProcessHandleCount.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        if not kernel.GetProcessHandleCount(kernel.GetCurrentProcess(), ctypes.byref(count)):
            raise ctypes.WinError(ctypes.get_last_error())
        handles = count.value
    print(
        f"{label}: traced={current} B peak={peak} B handles={handles} "
        f"threads={threading.active_count()} pool_open={engine.pool.checkedin()} "
        f"checked_out={engine.pool.checkedout()}",
        flush=True,
    )


def snapshot(sessions):
    with sessions() as db:
        return db.execute(select(Lesson.__table__).order_by(Lesson.id)).all()


def run_series(client, engine, sessions, payload, repetitions):
    sample("idle", engine)
    for batch in range(1, 4):
        for index in range(repetitions):
            created = client.post("/api/lessons", json=payload)
            assert created.status_code == 200, created.text
            lesson_id = created.json()["lesson"]["id"]
            read = client.get(f"/api/lessons/{lesson_id}")
            assert read.status_code == 200 and read.json()["lesson"]["id"] == lesson_id
            invalid = client.post("/api/lessons", json={**payload, "end": payload["start"]})
            assert invalid.status_code == 422, invalid.text
            invalid_patch = client.patch(f"/api/lessons/{lesson_id}", json={"status": "invalid"})
            assert invalid_patch.status_code == 422, invalid_patch.text
            deleted = client.delete(f"/api/lessons/{lesson_id}")
            assert deleted.status_code == 200 and deleted.json()["ok"] is True
            assert engine.pool.checkedout() == 0, (batch, index)
        assert not snapshot(sessions)
        sample(f"after batch {batch}", engine)
    print(f"PASS: {3 * repetitions} iterations, 5 HTTP operations/iteration, 0 residual lessons")


def inject_after_insert(_connection, _cursor, statement, params, _context, _executemany):
    if statement.lstrip().upper().startswith("INSERT INTO LESSONS "):
        raise OperationalError(statement, params, RuntimeError("PZ04 F2: write interrupted"))


def run_faults(client, engine, sessions, payload):
    anchor = client.post("/api/lessons", json=payload)
    assert anchor.status_code == 200, anchor.text
    lesson_id = anchor.json()["lesson"]["id"]
    payload = {**payload, "start": "12:00", "end": "13:00"}
    baseline = snapshot(sessions)
    with patch.object(engine.pool, "connect", side_effect=TimeoutError("PZ04 F1: checkout denied")) as connect:
        first = client.post("/api/lessons", json=payload)
        assert connect.call_count == 1
    results = [report_fault("F1 checkout denied", first, engine, sessions, baseline)]
    event.listen(engine, "after_cursor_execute", inject_after_insert)
    try:
        second = client.post("/api/lessons", json=payload)
    finally:
        event.remove(engine, "after_cursor_execute", inject_after_insert)
    results.append(report_fault("F2 INSERT interrupted before commit", second, engine, sessions, baseline))
    recovery = client.post("/api/lessons", json=payload)
    assert recovery.status_code == 200 and recovery.json()["ok"] is True
    assert len(snapshot(sessions)) == len(baseline) + 1 and engine.pool.checkedout() == 0
    print("Recovery after F1/F2: HTTP 200 | one new row | checked_out=0", flush=True)
    baseline = snapshot(sessions)
    third = client.post(
        f"/api/lessons/{lesson_id}/reschedule",
        json={"date": "9999-12-31", "start": "23:30"},
    )
    results.append(report_fault("F3 reschedule end outside datetime range", third, engine, sessions, baseline, invalid_input=True))
    return all(results)


def report_fault(label, response, engine, sessions, baseline, *, invalid_input=False):
    checked_out = engine.pool.checkedout()
    current = snapshot(sessions)
    unchanged = current == baseline
    is_json = response.headers.get("content-type", "").startswith("application/json")
    body = response.json() if is_json else {}
    expected = (
        response.status_code == 422 and body.get("ok") is False
        if invalid_input
        else 500 <= response.status_code < 600
    )
    success = response.is_success or body.get("ok") is True
    passed = expected and not success and unchanged and checked_out == 0
    print(
        f"{label}: {'PASS' if passed else 'FAIL'} | HTTP {response.status_code} | "
        f"ok={body.get('ok')} | lessons={len(baseline)}->{len(current)} equal={unchanged} | "
        f"checked_out={checked_out}",
        flush=True,
    )
    return passed


def run(mode, repetitions):
    with TemporaryDirectory(prefix="tutorflow-pz04-") as directory:
        path = Path(directory) / "schedule.db"
        engine = create_engine(f"sqlite+pysqlite:///{path.as_posix()}", pool_size=1, max_overflow=0)
        sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        try:
            assert student_models.StudentInvitation.__table__.metadata is database.Base.metadata
            database.Base.metadata.create_all(engine)
            with sessions.begin() as db:
                teacher = User(email="teacher@example.test", password_hash="fixture", first_name="Test", last_name="", role="teacher")
                db.add(teacher)
                db.flush()
                student = Student(teacher_id=teacher.id, first_name="Test", last_name="Student", grade="8", subject="Algebra")
                db.add(student)
                db.flush()
                teacher_id, student_id = teacher.id, student.id

            def teacher_for_test(db: Session = Depends(database.get_db)):
                return db.get(User, teacher_id)

            test_app = FastAPI()
            test_app.include_router(router)
            test_app.dependency_overrides[get_current_teacher] = teacher_for_test
            payload = {"student_id": student_id, "topic": "Algebra", "date": "2026-11-10", "start": "10:00", "end": "11:00"}
            with patch.object(database, "SessionLocal", sessions):
                with TestClient(test_app, raise_server_exceptions=False) as client:
                    if mode == "series":
                        run_series(client, engine, sessions, payload, repetitions)
                        passed = True
                    else:
                        passed = run_faults(client, engine, sessions, payload)
        finally:
            assert engine.pool.checkedout() == 0
            engine.dispose()
            if tracemalloc.is_tracing():
                sample("released", engine)
    print(f"temporary DB removed={not path.exists()}", flush=True)
    return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["series", "faults"])
    parser.add_argument("--repetitions", type=int, default=25, help="operations per batch in series mode")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    print(
        f"{platform.platform()} | Python {platform.python_version()} | mode={args.mode} | "
        f"dev={sys.flags.dev_mode} | tracemalloc={tracemalloc.is_tracing()} | "
        f"faulthandler={faulthandler.is_enabled()}",
        flush=True,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.mode == "series" and not tracemalloc.is_tracing():
        parser.error("series requires -X tracemalloc")
    return run(args.mode, args.repetitions)


if __name__ == "__main__":
    raise SystemExit(main())
