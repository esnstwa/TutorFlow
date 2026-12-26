from collections.abc import Generator
from datetime import date, datetime, time, timedelta, timezone

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.router import router as auth_router
from app.core.database import Base, get_db
from app.models import Lesson, Student, User
from app.web.router import get_current_teacher, router as web_router
from app.web.templating import STATIC_DIR
from app.schedule.calendar import MOSCOW


@pytest.fixture
def schedule_preferences_case() -> Generator[dict, None, None]:
    import app.auth.models  # Register auth tables before create_all.
    import app.students.models  # Register student tables used by schedule models.

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        first = User(email="calendar-first@example.test", password_hash="test-hash", first_name="Первый", role="teacher")
        second = User(email="calendar-second@example.test", password_hash="test-hash", first_name="Второй", role="teacher")
        student_user = User(email="calendar-student@example.test", password_hash="test-hash", first_name="Ученик", role="student")
        db.add_all([first, second, student_user])
        db.flush()
        first_student = Student(teacher_id=first.id, first_name="Ученик", grade="7", subject="Английский")
        second_student = Student(teacher_id=second.id, first_name="Другой ученик", grade="8", subject="Математика")
        db.add_all([first_student, second_student])
        db.flush()
        first_id, second_id, student_id = first.id, second.id, student_user.id
        first_student_id, second_student_id = first_student.id, second_student.id
        db.commit()

    current = {"user_id": first_id}

    def override_get_db() -> Generator[Session, None, None]:
        with factory() as db:
            yield db

    def override_teacher(db: Session = Depends(get_db)) -> User:
        teacher = db.get(User, current["user_id"])
        if teacher.role != "teacher":
            raise HTTPException(status_code=403, detail="Требуется роль преподавателя")
        return teacher

    test_app = FastAPI()
    test_app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    test_app.include_router(auth_router)
    test_app.include_router(web_router)
    test_app.dependency_overrides[get_db] = override_get_db
    test_app.dependency_overrides[get_current_teacher] = override_teacher
    try:
        with TestClient(test_app) as client:
            yield {
                "client": client,
                "factory": factory,
                "current": current,
                "teacher_id": first_id,
                "other_teacher_id": second_id,
                "student_user_id": student_id,
                "student_id": first_student_id,
                "other_student_id": second_student_id,
                "app": test_app,
            }
    finally:
        test_app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_calendar_display_preferences_persist_per_teacher(schedule_preferences_case: dict) -> None:
    case = schedule_preferences_case
    client = case["client"]

    initial = client.get("/api/schedule/preferences")
    assert initial.status_code == 200, initial.text
    assert initial.json()["preferences"] == {
        "display_start_minute": 540,
        "display_end_minute": 1260,
        "auto_repeat_enabled": False,
        "source_week_start": None,
        "timezone": "Europe/Moscow",
    }

    saved = client.patch(
        "/api/schedule/preferences",
        json={"display_start_minute": 540, "display_end_minute": 1260},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["preferences"]["display_start_minute"] == 540
    assert saved.json()["preferences"]["display_end_minute"] == 1260
    assert client.get("/api/schedule/preferences").json()["preferences"]["display_end_minute"] == 1260

    case["current"]["user_id"] = case["other_teacher_id"]
    other = client.get("/api/schedule/preferences")
    assert other.status_code == 200
    assert other.json()["preferences"]["display_start_minute"] == 540
    assert other.json()["preferences"]["display_end_minute"] == 1260


def test_first_preference_write_recovers_when_concurrent_insert_wins(
    schedule_preferences_case: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.schedule import recurrence

    case = schedule_preferences_case
    with case["factory"]() as winning_request:
        recurrence.save_display_range(
            winning_request,
            case["teacher_id"],
            display_start_minute=600,
            display_end_minute=1200,
        )
        winning_request.commit()

    with case["factory"]() as retrying_request:
        original_preference = recurrence._preference
        stale_read_used = False

        def stale_first_read(db: Session, teacher_id: int, *, lock: bool = False):
            nonlocal stale_read_used
            if db is retrying_request and not stale_read_used:
                stale_read_used = True
                return None
            return original_preference(db, teacher_id, lock=lock)

        monkeypatch.setattr(recurrence, "_preference", stale_first_read)
        saved = recurrence.save_display_range(
            retrying_request,
            case["teacher_id"],
            display_start_minute=540,
            display_end_minute=1260,
        )
        retrying_request.commit()

    assert stale_read_used
    assert saved["display_start_minute"] == 540
    assert saved["display_end_minute"] == 1260
    with case["factory"]() as db:
        assert recurrence.calendar_preferences(db, case["teacher_id"])["display_end_minute"] == 1260


def test_calendar_display_preferences_reject_invalid_intervals_without_saving(schedule_preferences_case: dict) -> None:
    case = schedule_preferences_case
    client = case["client"]
    response = client.patch(
        "/api/schedule/preferences",
        json={"display_start_minute": 1260, "display_end_minute": 540},
    )
    assert response.status_code == 422
    assert client.get("/api/schedule/preferences").json()["preferences"]["display_start_minute"] == 540


@pytest.mark.parametrize(
    "payload",
    [
        {"display_start_minute": 17, "display_end_minute": 600},
        {"display_start_minute": 0, "display_end_minute": 601},
    ],
)
def test_calendar_display_preferences_require_hour_boundaries(
    schedule_preferences_case: dict,
    payload: dict[str, int],
) -> None:
    case = schedule_preferences_case
    response = case["client"].patch("/api/schedule/preferences", json=payload)
    assert response.status_code == 422
    assert case["client"].get("/api/schedule/preferences").json()["preferences"] == {
        "display_start_minute": 540,
        "display_end_minute": 1260,
        "auto_repeat_enabled": False,
        "source_week_start": None,
        "timezone": "Europe/Moscow",
    }


def test_save_display_range_rejects_non_hour_boundary(schedule_preferences_case: dict) -> None:
    from app.schedule import recurrence

    case = schedule_preferences_case
    with case["factory"]() as db:
        with pytest.raises(ValueError, match="кратны часу"):
            recurrence.save_display_range(db, case["teacher_id"], display_start_minute=17)
        db.rollback()

    preferences = case["client"].get("/api/schedule/preferences").json()["preferences"]
    assert preferences["display_start_minute"] == 540
    assert preferences["display_end_minute"] == 1260


def test_calendar_preferences_cannot_target_another_user(schedule_preferences_case: dict) -> None:
    case = schedule_preferences_case
    response = case["client"].patch(
        "/api/schedule/preferences",
        json={"user_id": case["other_teacher_id"], "display_start_minute": 600, "display_end_minute": 1200},
    )
    assert response.status_code == 422
    assert case["client"].get("/api/schedule/preferences").json()["preferences"]["display_start_minute"] == 540


def test_schedule_range_is_rendered_but_does_not_change_lesson_times(schedule_preferences_case: dict) -> None:
    case = schedule_preferences_case
    source_week = _current_monday()
    lesson_id = _add_lesson(case, day=source_week, start="07:00")
    saved = case["client"].patch(
        "/api/schedule/preferences",
        json={"display_start_minute": 540, "display_end_minute": 1260},
    )
    assert saved.status_code == 200, saved.text

    page = case["client"].get("/schedule")
    assert page.status_code == 200, page.text
    assert 'data-display-start-minute="540"' in page.text
    assert 'data-display-end-minute="1260"' in page.text
    assert 'value="540" selected' in page.text
    events = case["client"].get("/api/lessons").json()["lessons"]
    lesson_event = next(item for item in events if item["id"] == lesson_id)
    assert (lesson_event["date_iso"], lesson_event["start"], lesson_event["end"]) == (source_week.isoformat(), "07:00", "08:00")
    with case["factory"]() as db:
        unchanged = db.get(Lesson, lesson_id)
        assert unchanged.start_at.strftime("%H:%M") == "07:00"
        assert unchanged.end_at - unchanged.start_at == timedelta(hours=1)


def _add_lesson(
    case: dict,
    *,
    day: date,
    start: str = "10:00",
    duration_minutes: int = 60,
    status: str = "scheduled",
    topic: str = "Тема",
    teacher_id: int | None = None,
    student_id: int | None = None,
    teacher_note: str = "",
) -> int:
    start_at = datetime.combine(day, time.fromisoformat(start), tzinfo=MOSCOW)
    lesson = Lesson(
        teacher_id=teacher_id or case["teacher_id"],
        student_id=student_id or case["student_id"],
        subject="Английский",
        topic=topic,
        start_at=start_at,
        end_at=start_at + timedelta(minutes=duration_minutes),
        location="Онлайн",
        meeting_url="https://example.test/lesson",
        teacher_note=teacher_note,
        status=status,
    )
    with case["factory"]() as db:
        db.add(lesson)
        db.commit()
        return lesson.id


def _current_monday() -> date:
    today = datetime.now(MOSCOW).date()
    return today - timedelta(days=today.weekday())


def test_manual_week_copy_creates_future_weeks_once_and_preserves_conflicts(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence, WeeklyScheduleTemplate, WeeklyScheduleTemplateSet

    case = schedule_preferences_case
    source_week = _current_monday()
    source_id = _add_lesson(case, day=source_week, topic="Шаблон")
    cancelled_id = _add_lesson(case, day=source_week + timedelta(days=1), start="11:00", status="cancelled")
    conflict_id = _add_lesson(
        case,
        day=source_week + timedelta(days=14),
        topic="Ручное занятие",
        teacher_note="Не менять",
    )
    payload = {"source_week_start": source_week.isoformat(), "weeks": 3}

    response = case["client"].post("/api/schedule/copy-week", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["created_occurrences"] == 2
    assert response.json()["skipped_occurrences"] == 1

    repeated = case["client"].post("/api/schedule/copy-week", json=payload)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["created_occurrences"] == 0
    assert repeated.json()["skipped_occurrences"] == 0

    with case["factory"]() as db:
        lessons = db.query(Lesson).order_by(Lesson.start_at, Lesson.id).all()
        assert len(lessons) == 5
        assert db.query(WeeklyScheduleTemplateSet).count() == 1
        assert db.query(WeeklyScheduleTemplate).count() == 1
        assert db.query(WeeklyScheduleOccurrence).count() == 3
        source = db.get(Lesson, source_id)
        cancelled = db.get(Lesson, cancelled_id)
        manual = db.get(Lesson, conflict_id)
        copies = [item for item in lessons if item.id not in {source_id, cancelled_id, conflict_id}]
        assert source.status == "scheduled" and source.topic == "Шаблон"
        assert cancelled.status == "cancelled"
        assert manual.topic == "Ручное занятие"
        assert manual.teacher_note == "Не менять"
        assert [item.start_at.date() for item in copies] == [source_week + timedelta(days=7), source_week + timedelta(days=21)]
        assert all(item.status == "scheduled" and item.start_at.strftime("%H:%M") == "10:00" for item in copies)
        assert all(item.teacher_note == "" for item in copies)
        assert db.query(Lesson).filter(Lesson.topic == "Шаблон").count() == 3

    preferences = case["client"].get("/api/schedule/preferences").json()["preferences"]
    assert preferences["auto_repeat_enabled"] is False

    invalid = case["client"].post("/api/schedule/copy-week", json={**payload, "weeks": 53})
    assert invalid.status_code == 422


def test_copy_can_use_cancelled_slot_and_repeat_respects_deleted_copy(schedule_preferences_case):
    case = schedule_preferences_case
    week = _current_monday()
    _add_lesson(case, day=week)
    _add_lesson(case, day=week + timedelta(days=7), status="cancelled")
    client = case["client"]
    payload = {"source_week_start": week.isoformat()}
    result = client.post("/api/schedule/copy-week", json={**payload, "weeks": 1})
    assert result.json()["created_occurrences"] == 1
    with case["factory"]() as db:
        copy_id = db.scalars(select(Lesson.id).order_by(Lesson.id.desc())).first()
    assert client.delete(f"/api/lessons/{copy_id}").status_code == 200
    repeated = client.put("/api/schedule/repeat", json={**payload, "enabled": True})
    assert repeated.json()["created_occurrences"] == 0
    assert client.get(f"/api/lessons/{copy_id}").status_code == 404
    assert client.get("/api/schedule/preferences").json()["preferences"]["display_start_minute"] == 540


def test_manual_slot_check_uses_the_same_teacher_lock_as_week_copy(
    schedule_preferences_case: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import services
    from app.schedule import recurrence

    case = schedule_preferences_case
    source_week = _current_monday()
    _add_lesson(case, day=source_week, topic="Сериализованный слот")
    lock_calls: list[int] = []
    original_lock = getattr(recurrence, "lock_schedule_writes", None)

    def tracked_lock(db: Session, teacher_id: int):
        lock_calls.append(teacher_id)
        if original_lock is not None:
            return original_lock(db, teacher_id)
        return None

    monkeypatch.setattr(recurrence, "lock_schedule_writes", tracked_lock, raising=False)
    with case["factory"]() as db:
        recurrence.copy_schedule_to_future_weeks(
            db,
            case["teacher_id"],
            source_week_start=source_week,
            weeks=1,
            now=datetime.combine(source_week, time.min, tzinfo=MOSCOW),
        )
        db.commit()

    with case["factory"]() as db:
        copied = db.query(Lesson).filter(Lesson.topic == "Сериализованный слот").order_by(Lesson.start_at).all()[1]
        with pytest.raises(ValueError, match="время уже занято"):
            services.ensure_lesson_slot(db, case["teacher_id"], copied.start_at, copied.end_at, status="scheduled")

    assert lock_calls == [case["teacher_id"], case["teacher_id"]]


def test_manual_week_copy_retries_a_conflict_after_the_slot_is_freed(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence

    case = schedule_preferences_case
    source_week = _current_monday()
    source_id = _add_lesson(case, day=source_week, topic="Повтор после конфликта")
    conflict_id = _add_lesson(case, day=source_week + timedelta(days=7), topic="Временный конфликт")
    payload = {"source_week_start": source_week.isoformat(), "weeks": 1}

    first = case["client"].post("/api/schedule/copy-week", json=payload)
    assert first.status_code == 200, first.text
    assert first.json()["created_occurrences"] == 0
    assert first.json()["skipped_occurrences"] == 1

    with case["factory"]() as db:
        db.delete(db.get(Lesson, conflict_id))
        db.commit()

    retry = case["client"].post("/api/schedule/copy-week", json=payload)
    assert retry.status_code == 200, retry.text
    assert retry.json()["created_occurrences"] == 1
    assert retry.json()["skipped_occurrences"] == 0

    with case["factory"]() as db:
        copies = db.query(Lesson).filter(Lesson.topic == "Повтор после конфликта").order_by(Lesson.start_at).all()
        occurrence = db.query(WeeklyScheduleOccurrence).one()
        assert [item.id for item in copies] == [source_id, occurrence.lesson_id]
        assert occurrence.state == "created"
        assert occurrence.occurrence_date == source_week + timedelta(days=7)
        assert db.query(WeeklyScheduleOccurrence).count() == 1


def test_manual_week_copy_can_use_a_generated_week_as_its_source(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence

    case = schedule_preferences_case
    source_week = _current_monday()
    source_id = _add_lesson(case, day=source_week, topic="Цепочка копирования")

    first = case["client"].post(
        "/api/schedule/copy-week",
        json={"source_week_start": source_week.isoformat(), "weeks": 1},
    )
    assert first.status_code == 200, first.text
    assert first.json()["created_occurrences"] == 1

    generated_week = source_week + timedelta(days=7)
    second = case["client"].post(
        "/api/schedule/copy-week",
        json={"source_week_start": generated_week.isoformat(), "weeks": 1},
    )
    assert second.status_code == 200, second.text
    assert second.json()["created_occurrences"] == 1

    repeated = case["client"].post(
        "/api/schedule/copy-week",
        json={"source_week_start": generated_week.isoformat(), "weeks": 1},
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["created_occurrences"] == 0

    with case["factory"]() as db:
        lessons = db.query(Lesson).filter(Lesson.topic == "Цепочка копирования").order_by(Lesson.start_at).all()
        occurrences = db.query(WeeklyScheduleOccurrence).filter(
            WeeklyScheduleOccurrence.lesson_id.in_([item.id for item in lessons if item.id != source_id])
        ).all()
        assert [item.start_at.date() for item in lessons] == [
            source_week,
            source_week + timedelta(days=7),
            source_week + timedelta(days=14),
        ]
        assert len(occurrences) == 2
        assert db.query(WeeklyScheduleOccurrence).count() == 2
        assert all(item.status == "scheduled" and item.teacher_note == "" for item in lessons[1:])


def test_weekly_repeat_can_use_a_generated_week_as_its_source(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence, WeeklyScheduleTemplate, WeeklyScheduleTemplateSet

    case = schedule_preferences_case
    source_week = _current_monday()
    source_id = _add_lesson(case, day=source_week, topic="Повтор из скопированной недели")
    copied = case["client"].post(
        "/api/schedule/copy-week",
        json={"source_week_start": source_week.isoformat(), "weeks": 1},
    )
    assert copied.status_code == 200, copied.text
    assert copied.json()["created_occurrences"] == 1

    generated_week = source_week + timedelta(days=7)
    repeated = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": generated_week.isoformat()},
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["preferences"]["source_week_start"] == generated_week.isoformat()

    with case["factory"]() as db:
        occurrence = db.query(WeeklyScheduleOccurrence).filter(
            WeeklyScheduleOccurrence.occurrence_date == generated_week,
        ).one()
        generated_lesson = db.get(Lesson, occurrence.lesson_id)
        assert generated_lesson is not None and generated_lesson.id != source_id
        template_set = db.query(WeeklyScheduleTemplateSet).filter(
            WeeklyScheduleTemplateSet.teacher_id == case["teacher_id"],
            WeeklyScheduleTemplateSet.source_week_start == generated_week,
        ).one()
        template = db.query(WeeklyScheduleTemplate).filter(
            WeeklyScheduleTemplate.template_set_id == template_set.id,
        ).one()
        assert template.source_lesson_id == generated_lesson.id


def test_manual_week_copy_skips_past_occurrences(schedule_preferences_case: dict) -> None:
    from app.schedule.recurrence import copy_schedule_to_future_weeks

    case = schedule_preferences_case
    source_week = _current_monday() - timedelta(days=28)
    source_id = _add_lesson(case, day=source_week, start="10:00", topic="Старый шаблон")
    now = datetime.combine(source_week + timedelta(days=14), time(11, 0), tzinfo=MOSCOW)

    with case["factory"]() as db:
        result = copy_schedule_to_future_weeks(
            db,
            case["teacher_id"],
            source_week_start=source_week,
            weeks=3,
            now=now,
        )
        db.commit()

    assert result.created == 1
    assert result.skipped_past == 2
    with case["factory"]() as db:
        lessons = db.query(Lesson).filter(Lesson.topic == "Старый шаблон").order_by(Lesson.start_at).all()
        assert len(lessons) == 2
        assert lessons[0].id == source_id
        assert lessons[1].start_at.date() == source_week + timedelta(days=21)


def test_weekly_repeat_copies_only_scheduled_source_and_is_idempotent(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence, WeeklyScheduleTemplate

    case = schedule_preferences_case
    source_week = _current_monday()
    source_id = _add_lesson(
        case,
        day=source_week,
        topic="Разговорная практика",
        teacher_note="Не копировать личную заметку",
    )
    cancelled_id = _add_lesson(case, day=source_week + timedelta(days=1), start="11:00", status="cancelled")

    response = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": source_week.isoformat()},
    )
    assert response.status_code == 200, response.text
    assert response.json()["created_occurrences"] == 1
    assert response.json()["preferences"]["source_week_start"] == source_week.isoformat()

    with case["factory"]() as db:
        templates = db.query(WeeklyScheduleTemplate).all()
        occurrences = db.query(WeeklyScheduleOccurrence).all()
        assert len(templates) == 1
        assert len(occurrences) == 1
        occurrence = occurrences[0]
        copied = db.get(Lesson, occurrence.lesson_id)
        assert copied is not None
        assert copied.id not in {source_id, cancelled_id}
        assert copied.start_at.date() == (source_week + timedelta(days=7))
        assert copied.start_at.strftime("%H:%M") == "10:00"
        assert copied.end_at - copied.start_at == timedelta(hours=1)
        assert copied.topic == "Разговорная практика"
        assert copied.teacher_note == ""
        assert copied.status == "scheduled"
        assert copied.materials == []
        assert copied.homeworks == []
        copied_id = copied.id

    again = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": source_week.isoformat()},
    )
    assert again.status_code == 200, again.text
    assert again.json()["created_occurrences"] == 0
    with case["factory"]() as db:
        assert db.query(WeeklyScheduleOccurrence).count() == 1
        assert db.get(Lesson, copied_id) is not None


def test_weekly_repeat_keeps_manual_edits_and_does_not_restore_deleted_occurrences(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence

    case = schedule_preferences_case
    source_week = _current_monday()
    _add_lesson(case, day=source_week, topic="Исходная тема")
    enabled = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": source_week.isoformat()},
    )
    assert enabled.status_code == 200, enabled.text

    with case["factory"]() as db:
        occurrence = db.query(WeeklyScheduleOccurrence).one()
        copied = db.get(Lesson, occurrence.lesson_id)
        copied.topic = "Изменено вручную"
        copied.status = "cancelled"
        copied.teacher_note = "Сохранить правку"
        copied_id = copied.id
        db.commit()

    repeated = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": source_week.isoformat()},
    )
    assert repeated.status_code == 200, repeated.text
    with case["factory"]() as db:
        copied = db.get(Lesson, copied_id)
        assert copied.topic == "Изменено вручную"
        assert copied.status == "cancelled"
        assert copied.teacher_note == "Сохранить правку"

    deleted = case["client"].delete(f"/api/lessons/{copied_id}")
    assert deleted.status_code == 200, deleted.text
    repeated_after_delete = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": source_week.isoformat()},
    )
    assert repeated_after_delete.status_code == 200, repeated_after_delete.text
    with case["factory"]() as db:
        occurrence = db.query(WeeklyScheduleOccurrence).one()
        assert occurrence.state == "deleted"
        assert occurrence.lesson_id is None
        assert db.get(Lesson, copied_id) is None


def test_weekly_repeat_does_not_overwrite_an_existing_future_lesson(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence

    case = schedule_preferences_case
    source_week = _current_monday()
    _add_lesson(case, day=source_week, topic="Шаблон")
    manual_id = _add_lesson(
        case,
        day=source_week + timedelta(days=7),
        topic="Ручное занятие",
        teacher_note="Не менять",
    )
    response = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": source_week.isoformat()},
    )
    assert response.status_code == 200, response.text
    assert response.json()["created_occurrences"] == 0
    assert response.json()["skipped_occurrences"] == 1
    with case["factory"]() as db:
        manual = db.get(Lesson, manual_id)
        assert manual.topic == "Ручное занятие"
        assert manual.teacher_note == "Не менять"
        occurrence = db.query(WeeklyScheduleOccurrence).one()
        assert occurrence.lesson_id is None
        assert occurrence.state == "skipped_conflict"


def test_weekly_repeat_source_replacement_is_explicit_and_disabling_keeps_existing_lessons(schedule_preferences_case: dict) -> None:
    case = schedule_preferences_case
    source_week = _current_monday()
    _add_lesson(case, day=source_week, topic="Первый шаблон")
    first = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": source_week.isoformat()},
    )
    assert first.status_code == 200, first.text

    second_source = source_week + timedelta(days=14)
    _add_lesson(case, day=second_source, topic="Новый шаблон", start="12:00")
    conflict = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": second_source.isoformat()},
    )
    assert conflict.status_code == 409
    assert conflict.json()["requires_replace"] is True

    replaced = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": second_source.isoformat(), "replace_source": True},
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["preferences"]["source_week_start"] == second_source.isoformat()
    assert replaced.json()["created_occurrences"] == 1

    stopped = case["client"].put("/api/schedule/repeat", json={"enabled": False})
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["preferences"]["auto_repeat_enabled"] is False
    with case["factory"]() as db:
        lessons = db.query(Lesson).all()
        assert any(item.topic == "Первый шаблон" for item in lessons)
        assert any(item.topic == "Новый шаблон" for item in lessons)
        assert any(item.topic == "Первый шаблон" and item.start_at.date() == source_week + timedelta(days=7) for item in lessons)


def test_repeat_handles_year_boundary_and_keeps_local_wall_time(schedule_preferences_case: dict) -> None:
    case = schedule_preferences_case
    december = date(datetime.now(MOSCOW).year + 1, 12, 31)
    source_week = december - timedelta(days=december.weekday())
    _add_lesson(case, day=source_week, start="23:30", duration_minutes=90, topic="Через полночь")
    response = case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": True, "source_week_start": source_week.isoformat()},
    )
    assert response.status_code == 200, response.text
    with case["factory"]() as db:
        copied = db.query(Lesson).filter(Lesson.topic == "Через полночь").order_by(Lesson.start_at.desc()).first()
        assert copied.start_at.date() == source_week + timedelta(days=7)
        assert copied.start_at.strftime("%H:%M") == "23:30"
        assert copied.end_at.date() == source_week + timedelta(days=8)
        assert copied.end_at.strftime("%H:%M") == "01:00"


def test_schedule_settings_and_repeat_endpoints_are_teacher_only(schedule_preferences_case: dict) -> None:
    case = schedule_preferences_case
    case["current"]["user_id"] = case["student_user_id"]
    assert case["client"].get("/api/schedule/preferences").status_code == 403
    assert case["client"].put(
        "/api/schedule/repeat",
        json={"enabled": False},
    ).status_code == 403
    assert case["client"].post(
        "/api/schedule/copy-week",
        json={"source_week_start": "2035-01-08", "weeks": 1},
    ).status_code == 403


def test_dst_wall_time_is_stable_for_gaps_and_ambiguous_times() -> None:
    from zoneinfo import ZoneInfo

    from app.schedule.recurrence import _local_start

    berlin = ZoneInfo("Europe/Berlin")
    spring_gap = _local_start(date(2027, 3, 28), 150, berlin)
    assert spring_gap.strftime("%Y-%m-%d %H:%M") == "2027-03-28 03:30"
    assert spring_gap.utcoffset() == timedelta(hours=2)

    autumn_fold = _local_start(date(2027, 10, 31), 150, berlin)
    assert autumn_fold.strftime("%Y-%m-%d %H:%M") == "2027-10-31 02:30"
    assert autumn_fold.fold == 0


def test_enabled_weekly_templates_catch_up_after_local_app_was_offline(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence
    from app.schedule.recurrence import reconcile_all_enabled_schedules, set_weekly_repeat

    case = schedule_preferences_case
    source_week = _current_monday()
    _add_lesson(case, day=source_week, topic="Первый преподаватель")
    _add_lesson(
        case,
        day=source_week,
        start="12:00",
        topic="Второй преподаватель",
        teacher_id=case["other_teacher_id"],
        student_id=case["other_student_id"],
    )
    with case["factory"]() as db:
        set_weekly_repeat(db, case["teacher_id"], enabled=True, source_week_start=source_week)
        set_weekly_repeat(db, case["other_teacher_id"], enabled=True, source_week_start=source_week)
        set_weekly_repeat(db, case["other_teacher_id"], enabled=False)
        db.commit()

    resumed_at = datetime.combine(source_week + timedelta(days=30), time(12), tzinfo=MOSCOW)
    result = reconcile_all_enabled_schedules(case["factory"], now=resumed_at)
    assert result.created == 1

    with case["factory"]() as db:
        occurrences = db.query(WeeklyScheduleOccurrence).all()
        assert len(occurrences) == 1
        copied = db.get(Lesson, occurrences[0].lesson_id)
        assert copied.teacher_id == case["teacher_id"]
        assert copied.start_at.date() > resumed_at.date()
        assert db.query(Lesson).filter(Lesson.teacher_id == case["other_teacher_id"], Lesson.topic == "Второй преподаватель").count() == 1


def test_reconciliation_does_not_create_an_occurrence_that_already_passed_today(schedule_preferences_case: dict) -> None:
    from app.schedule.models import WeeklyScheduleOccurrence
    from app.schedule.recurrence import reconcile_weekly_repeats, set_weekly_repeat

    case = schedule_preferences_case
    source_week = _current_monday() - timedelta(days=14)
    _add_lesson(case, day=source_week, start="10:00", topic="Источник")
    now = datetime.combine(source_week + timedelta(days=14), time(11), tzinfo=MOSCOW)
    with case["factory"]() as db:
        set_weekly_repeat(db, case["teacher_id"], enabled=True, source_week_start=source_week)
        result = reconcile_weekly_repeats(db, case["teacher_id"], now=now)
        db.commit()
    assert result.created == 1

    with case["factory"]() as db:
        occurrence = db.query(WeeklyScheduleOccurrence).one()
        copied = db.get(Lesson, occurrence.lesson_id)
        assert copied.start_at.date() == now.date() + timedelta(days=7)


def test_disabled_weekly_reconciliation_reads_preferences_without_lock(
    schedule_preferences_case: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.schedule import recurrence

    case = schedule_preferences_case
    with case["factory"]() as db:
        recurrence.save_display_range(db, case["teacher_id"], display_start_minute=60)
        db.commit()

    calls: list[bool] = []
    original = recurrence._preference

    def track_preference(db: Session, teacher_id: int, *, lock: bool = False):
        calls.append(lock)
        return original(db, teacher_id, lock=lock)

    monkeypatch.setattr(recurrence, "_preference", track_preference)
    with case["factory"]() as db:
        recurrence.reconcile_weekly_repeats(db, case["teacher_id"], now=datetime.now(MOSCOW))

    assert calls == [False]


def test_enabled_weekly_reconciliation_locks_the_preference_after_read(
    schedule_preferences_case: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.schedule import recurrence

    case = schedule_preferences_case
    source_week = _current_monday()
    _add_lesson(case, day=source_week, topic="Блокировка активного повтора")
    with case["factory"]() as db:
        recurrence.set_weekly_repeat(db, case["teacher_id"], enabled=True, source_week_start=source_week)
        db.commit()

    calls: list[bool] = []
    original = recurrence._preference

    def track_preference(db: Session, teacher_id: int, *, lock: bool = False):
        calls.append(lock)
        return original(db, teacher_id, lock=lock)

    monkeypatch.setattr(recurrence, "_preference", track_preference)
    with case["factory"]() as db:
        recurrence.reconcile_weekly_repeats(
            db,
            case["teacher_id"],
            now=datetime.combine(source_week, time.min, tzinfo=MOSCOW),
        )

    assert calls == [False, True]
