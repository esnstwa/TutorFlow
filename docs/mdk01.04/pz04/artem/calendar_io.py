"""R3 and R5–R6: one frozen calendar input and a single loader change."""
import argparse
import hashlib
import json
import os
import runpy
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from threading import local
from time import perf_counter_ns, thread_time_ns

from execution import PROTOCOL, blocks, freeze, write
from joined_source import JoinedCalendarSource
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

import app.students.models  # noqa: F401 - register calendar serializer relations
from app.models import Homework, HomeworkRecipient, Lesson, Student, User
from app.schedule.calendar import MOSCOW, CalendarEventService
from app.schedule.sqlalchemy_source import SQLAlchemyCalendarEventSource
from app.services import lesson_dict

ORIGINAL = Path("tests/test_schedule_calendar_sqlalchemy.py")
ORIGINAL_BLOB = "e819b2de4593e3d3c9117873f3d1ac8630b5717e"
LAB_DB = os.getenv("PZ04_LAB_DB", "pz04_lab")
if LAB_DB not in {"pz04_lab", "pz04_lab_review", "pz04_lab_confirm"}:
    raise ValueError("Only dedicated PZ04 database names are allowed")
LAB_URL = f"postgresql+psycopg://postgres@127.0.0.1:55484/{LAB_DB}"


def projection(session, teacher, dates, source):
    service = CalendarEventService(source(session, lesson_dict))
    return service.list_events(teacher_id=teacher, date_from=dates[0], date_to=dates[1])


@contextmanager
def original_data(out):
    content = ORIGINAL.read_bytes().replace(b"\r\n", b"\n")
    blob = hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
    assert blob == ORIGINAL_BLOB
    freeze(out / "original-input.json", {"path": str(ORIGINAL), "blob": blob, "date": "2026-11-10",
           "fixture": content.decode("utf-8"), "calls": 32})
    fixture = runpy.run_path(str(ORIGINAL))
    stream = fixture["calendar_db"].__wrapped__()
    case = next(stream)
    fixture["test_shared_consumer_returns_same_calendar_for_both_sources"](case)
    engine = case["db"].get_bind()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield engine, factory, [case["teacher_id"]] * 32, (date(2026, 11, 10),) * 2
    finally:
        next(stream, None)


@contextmanager
def scaled_data(out):
    engine = create_engine(LAB_URL, pool_size=8, max_overflow=0)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    start = datetime(2027, 1, 1, tzinfo=MOSCOW)
    teachers, snapshot = [], []
    with factory.begin() as session:
        assert session.scalar(text("select current_database()")) == LAB_DB
        assert not session.scalar(select(User.id).where(User.email.like("pz4-cal-%")).limit(1)), (
            "Recreate the disposable database before repeating the scaled series"
        )
        for t in range(8):
            teacher = User(email=f"pz4-cal-{t}@example.test", role="teacher", password_hash="fixture", first_name=f"Teacher {t}")
            session.add(teacher)
            session.flush()
            teachers.append(teacher.id)
            for s in range(4):
                user = User(email=f"pz4-cal-{t}-{s}@example.test", role="student", password_hash="fixture", first_name=f"Student {s}")
                session.add(user)
                session.flush()
                student = Student(teacher_id=teacher.id, user_id=user.id, first_name=f"Ученик {s}", grade="8", subject="Математика")
                session.add(student)
                session.flush()
                for index in range(32):
                    stamp = start + timedelta(hours=index * 4 + s)
                    lesson = Lesson(teacher_id=teacher.id, student_id=student.id, subject="Математика",
                                    topic=str(index), start_at=stamp, end_at=stamp+timedelta(hours=1))
                    session.add(lesson)
                    session.flush()
                    snapshot.append(("lesson", teacher.id, student.id, lesson.id, stamp.isoformat()))
                for index in range(8):
                    homework = Homework(teacher_id=teacher.id, title=f"Задание {index}")
                    session.add(homework)
                    session.flush()
                    stamp = start + timedelta(hours=index)
                    item = HomeworkRecipient(homework_id=homework.id, student_id=student.id,
                                             status="SUBMITTED", submitted_at=stamp)
                    session.add(item)
                    session.flush()
                    snapshot.append(("review", teacher.id, student.id, item.id, stamp.isoformat()))
    freeze(out / "scaled-input.json", {"snapshot": snapshot, "schedule": teachers*4,
           "date_from": "2027-01-01", "date_to": "2027-01-07", "pool_size": 8, "max_overflow": 0})
    try:
        yield engine, factory, teachers * 4, (date(2027, 1, 1), date(2027, 1, 7))
    finally:
        engine.dispose()


@contextmanager
def retained_data(out):
    evidence = json.loads((out / "scaled-input.json").read_text(encoding="utf-8"))
    teachers = evidence["schedule"][:8]
    engine = create_engine(LAB_URL, pool_size=8, max_overflow=0)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with factory() as db:
            assert db.scalar(text("select current_database()")) == LAB_DB
            lessons = db.execute(select(Lesson.teacher_id, Lesson.student_id, Lesson.id, Lesson.start_at)).all()
            reviews = db.execute(select(Homework.teacher_id, HomeworkRecipient.student_id,
                                        HomeworkRecipient.id, HomeworkRecipient.submitted_at)
                                 .select_from(HomeworkRecipient)
                                 .join(Homework, Homework.id == HomeworkRecipient.homework_id)).all()
        def snapshot(rows, label):
            return [(label, t, s, i, stamp.astimezone(MOSCOW).isoformat()) for t,s,i,stamp in rows]
        assert sorted(snapshot(lessons,"lesson") + snapshot(reviews,"review")) == sorted(
            tuple(item) for item in evidence["snapshot"])
        yield engine, factory, teachers * 4, (date(2027, 1, 1), date(2027, 1, 7))
    finally:
        engine.dispose()


def samples(engine, factory, schedule, dates, out, ab_matrices, label, review=False, infrastructure=False):
    state = local()

    @event.listens_for(engine, "before_cursor_execute")
    def before(conn, cursor, statement, params, context, many):
        context.pz4_query_start = perf_counter_ns()

    @event.listens_for(engine, "after_cursor_execute")
    def after(conn, cursor, statement, params, context, many):
        if getattr(state, "queries", None) is not None:
            state.queries.append(perf_counter_ns() - context.pz4_query_start)

    def view(teacher, source):
        state.queries = []
        with factory() as session:
            began, cpu = perf_counter_ns(), thread_time_ns()
            rows = projection(session, teacher, dates, source)
            ended = perf_counter_ns()
            cpu_ns = thread_time_ns() - cpu
        return rows, {"teacher": teacher, "start_ns": began, "end_ns": ended, "cpu_ns": cpu_ns,
                          "sql_count": len(state.queries), "sql_ns": state.queries}

    expected = [view(teacher, SQLAlchemyCalendarEventSource)[0] for teacher in schedule]
    assert expected == [view(teacher, JoinedCalendarSource)[0] for teacher in schedule]

    def serial(source):
        return [view(teacher, source) for teacher in schedule]

    def concurrent(workers, source):
        with ThreadPoolExecutor(workers) as executor:
            return list(executor.map(lambda teacher: view(teacher, source), schedule))

    for name, sequence in ab_matrices.items():
        rows = []
        if review:
            from warmup import observe, review_blocks

            modes = ("A", "B") if label == "original" else (1, 2, 4, 8)
            series = observe(review_blocks(modes, infrastructure=infrastructure))
        else:
            series = ((block, mode, block < 2, None) for block, mode in sequence)
        for block, mode, warming, record in series:
            source = JoinedCalendarSource if mode == "B" else SQLAlchemyCalendarEventSource
            began = perf_counter_ns()
            if isinstance(mode, int) and mode > 1:
                result = concurrent(mode, source)
            else:
                result = serial(source)
            elapsed = perf_counter_ns()-began
            assert expected == [part for part, _ in result]
            rows.append({"block": block, "mode": mode, "warmup": warming, "wall_ns": elapsed,
                             "calls": [details for _, details in result], "equivalent": True})
            checksum = (out / f"{label}-input.sha256").read_text(encoding="ascii").split()[0]
            write(out / f"{name}.json", {"protocol": PROTOCOL, "source_sha256": checksum,
                  "database": engine.dialect.name, "cache": "warm", "infrastructure_warmup": infrastructure, "rows": rows})
            print(name, block, mode, round(elapsed/1e6, 2), "warmup" if warming else "sample", flush=True)
            if record:
                record(median(call["end_ns"] - call["start_ns"] for _, call in result)
                       if label == "original" else elapsed)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--scope", choices=("original", "scaled", "both"), default="both")
    parser.add_argument("--review-warmup", action="store_true")
    parser.add_argument("--retained-snapshot", action="store_true")
    args = parser.parse_args()
    ab = [(block, mode) for block, order in enumerate(("AB", "BA", "AB", "BA", "AB", "BA", "AB"))
          for mode in order]
    if args.scope != "scaled":
        with original_data(args.out) as env:
            samples(*env, args.out, {"calendar-ab-pz02": ab}, "original", args.review_warmup)
    if args.retained_snapshot:
        with retained_data(args.out) as env:
            samples(*env, args.out, {"calendar-io": ()}, "scaled", True, True)
        return
    if args.scope != "original":
        with scaled_data(args.out) as env:
            if args.review_warmup:
                samples(*env, args.out, {"calendar-io": ()}, "scaled", True)
                return
            samples(*env, args.out, {"calendar-io": blocks((1, 2, 4, 8)),
                                    "calendar-ab-postgres": ab}, "scaled")


if __name__ == "__main__":
    main()
