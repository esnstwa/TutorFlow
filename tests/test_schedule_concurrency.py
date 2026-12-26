from __future__ import annotations

import os
import threading
import time
from datetime import date, datetime, time as day_time, timedelta

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.main import app as _app  # Register every mapped table for metadata.create_all.
from app.models import Lesson, Student, User
from app.schedule.calendar import MOSCOW
from app.schedule.models import CalendarPreference, WeeklyScheduleOccurrence
from app.schedule.recurrence import copy_schedule_to_future_weeks
from app.services import ensure_lesson_slot


POSTGRES_URL_ENV = "TUTORFLOW_TEST_POSTGRES_URL"
POSTGRES_TEST_TARGET = ("postgresql+psycopg", "127.0.0.1", 55433, "tutorflow_schedule_concurrency_test")
COPY_APPLICATION_NAME = "tutorflow_schedule_copy_lock_test"


@pytest.mark.skipif(not os.environ.get(POSTGRES_URL_ENV), reason="requires a dedicated isolated PostgreSQL test database")
def test_manual_slot_reservation_serializes_week_copy_on_postgres() -> None:
    url_value = os.environ[POSTGRES_URL_ENV]
    url = make_url(url_value)
    target = (url.drivername, url.host, url.port, url.database)
    assert target == POSTGRES_TEST_TARGET, "refusing to run outside the dedicated loopback PostgreSQL test target"

    engine = create_engine(url, pool_pre_ping=True)
    copy_engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args={"application_name": COPY_APPLICATION_NAME},
    )
    copy_finished = threading.Event()
    copy_attempting = threading.Event()
    manual_checked = threading.Event()
    release_manual = threading.Event()
    errors: list[BaseException] = []
    copy_results = []
    manual_backend_pids = []
    schema_owned = False
    threads_finished = True

    try:
        with engine.connect() as connection:
            existing_relation = connection.execute(
                text(
                    "SELECT n.nspname, c.relname FROM pg_catalog.pg_class AS c "
                    "JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace "
                    "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') "
                    "AND n.nspname NOT LIKE 'pg_toast%' "
                    "AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f') LIMIT 1"
                )
            ).first()
        assert existing_relation is None, "refusing to run against a non-empty dedicated PostgreSQL database"
        schema_owned = True
        Base.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        CopySessionLocal = sessionmaker(bind=copy_engine, autoflush=False, expire_on_commit=False)

        source_week = date(2035, 1, 1)
        source_week -= timedelta(days=source_week.weekday())
        source_start = datetime.combine(source_week, day_time(10), tzinfo=MOSCOW)
        target_start = source_start + timedelta(days=7)
        with SessionLocal() as db:
            teacher = User(
                email="schedule-lock-teacher@example.test",
                password_hash="test-hash",
                first_name="Преподаватель",
                role="teacher",
            )
            student_user = User(
                email="schedule-lock-student@example.test",
                password_hash="test-hash",
                first_name="Ученик",
                role="student",
            )
            db.add_all([teacher, student_user])
            db.flush()
            student = Student(
                teacher_id=teacher.id,
                first_name="Ученик",
                grade="7",
                subject="Английский",
            )
            db.add_all([
                student,
                CalendarPreference(user_id=teacher.id),
            ])
            db.flush()
            db.add(Lesson(
                teacher_id=teacher.id,
                student_id=student.id,
                subject="Английский",
                topic="Исходное занятие",
                start_at=source_start,
                end_at=source_start + timedelta(hours=1),
                location="Онлайн",
                status="scheduled",
            ))
            teacher_id, student_id = teacher.id, student.id
            db.commit()

        def reserve_manual_slot() -> None:
            try:
                with SessionLocal() as db:
                    ensure_lesson_slot(
                        db,
                        teacher_id,
                        target_start,
                        target_start + timedelta(hours=1),
                        status="scheduled",
                    )
                    manual_backend_pids.append(db.scalar(text("SELECT pg_backend_pid()")))
                    manual_checked.set()
                    if not release_manual.wait(timeout=15):
                        raise TimeoutError("manual reservation was not released")
                    db.add(Lesson(
                        teacher_id=teacher_id,
                        student_id=student_id,
                        subject="Английский",
                        topic="Занятие созданное вручную",
                        start_at=target_start,
                        end_at=target_start + timedelta(hours=1),
                        location="Онлайн",
                        status="scheduled",
                    ))
                    db.commit()
            except BaseException as error:
                errors.append(error)

        def copy_week() -> None:
            copy_attempting.set()
            try:
                with CopySessionLocal() as db:
                    result = copy_schedule_to_future_weeks(
                        db,
                        teacher_id,
                        source_week_start=source_week,
                        weeks=1,
                        now=datetime.combine(source_week, day_time.min, tzinfo=MOSCOW),
                    )
                    db.commit()
                    copy_results.append(result)
            except BaseException as error:
                errors.append(error)
            finally:
                copy_finished.set()

        manual_thread = threading.Thread(target=reserve_manual_slot, name="manual-slot-reservation")
        copy_thread = threading.Thread(target=copy_week, name="weekly-copy")
        manual_thread.start()
        try:
            assert manual_checked.wait(timeout=10), f"manual slot check failed: {errors!r}"
            copy_thread.start()
            assert copy_attempting.wait(timeout=10)

            deadline = time.monotonic() + 8
            copy_is_blocked = False
            while time.monotonic() < deadline and not copy_finished.is_set():
                with engine.connect() as observer:
                    activity = observer.execute(
                        text(
                            "SELECT pid, wait_event_type, pg_blocking_pids(pid) AS blocker_pids "
                            "FROM pg_stat_activity WHERE application_name = :application_name AND state = 'active'"
                        ),
                        {"application_name": COPY_APPLICATION_NAME},
                    ).mappings().all()
                manual_pid = manual_backend_pids[0]
                if any(
                    row["wait_event_type"] == "Lock" and manual_pid in row["blocker_pids"]
                    for row in activity
                ):
                    copy_is_blocked = True
                    break
                time.sleep(0.05)

            assert copy_is_blocked, "copy did not wait on the manual reservation's PostgreSQL row lock"
        finally:
            release_manual.set()
            manual_thread.join(timeout=15)
            if copy_thread.ident is not None:
                copy_thread.join(timeout=15)
            threads_finished = not manual_thread.is_alive() and not copy_thread.is_alive()

        assert not manual_thread.is_alive(), "manual reservation thread did not finish"
        assert not copy_thread.is_alive(), "copy thread did not finish"
        assert not errors, f"concurrent operation failed: {errors!r}"
        assert len(copy_results) == 1
        assert copy_results[0].created == 0
        assert copy_results[0].skipped == 1

        with SessionLocal() as db:
            target_lessons = db.scalars(
                select(Lesson).where(
                    Lesson.teacher_id == teacher_id,
                    Lesson.start_at == target_start,
                    Lesson.end_at == target_start + timedelta(hours=1),
                )
            ).all()
            assert len(target_lessons) == 1
            assert target_lessons[0].topic == "Занятие созданное вручную"
            occurrence = db.scalar(
                select(WeeklyScheduleOccurrence).where(
                    WeeklyScheduleOccurrence.occurrence_date == target_start.date(),
                )
            )
            assert occurrence is not None
            assert occurrence.state == "skipped_conflict"
            assert occurrence.lesson_id is None
    finally:
        if schema_owned and threads_finished:
            Base.metadata.drop_all(engine)
        copy_engine.dispose()
        engine.dispose()
