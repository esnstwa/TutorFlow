from contextlib import closing
from datetime import datetime
import sqlite3

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Lesson, Student, User
from app.schedule.calendar import CalendarEventService
from app.schedule.sqlalchemy_source import SQLAlchemyCalendarEventSource
from app.services import lesson_dict


@pytest.mark.parametrize("scenario", ["success", "acquire-error", "work-error", "empty"])
def test_calendar_resource_lifetime(tmp_path, monkeypatch, scenario):
    path = tmp_path / "calendar.sqlite3"
    connect_error = sqlite3.OperationalError("controlled connection refusal")
    work_error = ValueError("controlled serializer failure on second lesson")
    attempts = 0

    def connect():
        nonlocal attempts
        attempts += 1
        if scenario == "acquire-error":
            raise connect_error
        return sqlite3.connect(path)

    def database_contents():
        with closing(sqlite3.connect(path)) as connection:
            return tuple(connection.iterdump())

    seed_engine = create_engine(f"sqlite+pysqlite:///{path}")
    try:
        Base.metadata.create_all(seed_engine)
        with Session(seed_engine) as seed:
            teacher = User(email="owner@example.test", password_hash="fixture",
                           first_name="Teacher", role="teacher")
            seed.add(teacher)
            seed.flush()
            teacher_id = teacher.id
            student = Student(teacher_id=teacher_id, first_name="Student",
                              grade="8", subject="Math")
            seed.add(student)
            seed.flush()
            for hour in (9, 11):
                seed.add(Lesson(
                    teacher_id=teacher_id, student_id=student.id, subject="Math",
                    topic=f"Lesson {hour}", start_at=datetime(2026, 12, 1, hour),
                    end_at=datetime(2026, 12, 1, hour + 1),
                ))
            seed.commit()
    finally:
        seed_engine.dispose()

    original = database_contents()
    engine = create_engine(f"sqlite+pysqlite:///{path}", creator=connect, pool_size=1, max_overflow=0)
    serialized = []
    results = []

    def serialize(lesson):
        serialized.append(lesson.id)
        if scenario == "work-error" and len(serialized) == 2:
            raise work_error
        assert not db.autoflush
        return lesson_dict(lesson)

    result = None
    try:
        with Session(engine) as db:
            real_scalars = db.scalars

            def observe_scalars(*args, **kwargs):
                obtained = real_scalars(*args, **kwargs)
                results.append(obtained)
                return obtained

            monkeypatch.setattr(db, "scalars", observe_scalars)
            source = SQLAlchemyCalendarEventSource(db, serialize)
            service = CalendarEventService(source)
            pending = User(email="pending@example.test", password_hash="fixture",
                           first_name="Pending", role="teacher")
            db.add(pending)
            if scenario == "acquire-error":
                with pytest.raises(OperationalError) as error:
                    result = service.list_events(teacher_id=teacher_id)
                assert error.value.orig is connect_error
                assert result is None and not results and not serialized
                assert engine.pool.checkedout() == 0
            elif scenario == "work-error":
                with pytest.raises(ValueError) as error:
                    result = service.list_events(teacher_id=teacher_id)
                assert error.value is work_error
                assert result is None and len(serialized) == 2 and len(results) == 1
            elif scenario == "empty":
                assert source.lessons_for_teacher(teacher_id + 100) == []
                assert len(results) == 1 and not serialized
            else:
                result = service.list_events(teacher_id=teacher_id)
                assert [event.details["topic"] for event in result] == ["Lesson 9", "Lesson 11"]
                assert len(results) == 2

            assert all(item.closed for item in results)
            assert db.autoflush and pending in db.new and pending.id is None
            assert db.in_transaction()
            assert engine.pool.checkedout() == (scenario != "acquire-error")
            print(f"{scenario}: result={scenario in ('success', 'empty')} "
                  f"closed_results={sum(item.closed for item in results)}/{len(results)} "
                  f"checkout_before_owner_exit={engine.pool.checkedout()} "
                  f"exception={type(error.value).__name__ if scenario.endswith('error') else '-'}")
        assert engine.pool.checkedout() == 0
        assert not db.in_transaction()
        assert attempts == 1
        assert database_contents() == original
        print("owner exit: checkout=0 transaction=False database unchanged")
    finally:
        engine.dispose()
