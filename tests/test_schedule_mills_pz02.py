"""Checks derived from the preregistered FR-07 and FR-16 acceptance criteria."""
import pytest
from sqlalchemy import select

from app.models import Lesson
from tests.test_schedule_pz02 import lesson_payload, schedule_case


def snapshot(case):
    with case["session_factory"]() as db:
        return db.execute(select(Lesson.__table__).order_by(Lesson.id)).all()


def create(case, **changes):
    payload = lesson_payload(case["active_student_id"])
    return case["client"].post("/api/lessons", json={**payload, **changes})


def assert_created(case, response, **fields):
    assert response.status_code == 200, response.text
    lesson = response.json()["lesson"]
    with case["session_factory"]() as db:
        row = db.get(Lesson, lesson["id"])
        assert row is not None
        for field, expected in fields.items():
            assert lesson[field] == expected, field
            assert getattr(row, field) == expected, field
    return lesson


def test_t1_explicit_subject_overrides_profile_after_trimming(schedule_case):
    assert_created(schedule_case, create(schedule_case, subject="  Физика  "), subject="Физика")


def test_t2_missing_subject_uses_selected_student_profile(schedule_case):
    assert_created(schedule_case, create(schedule_case), subject="Математика")


@pytest.mark.parametrize("subject", ["", "  ", None], ids=["empty", "spaces", "null"])
def test_t3_invalid_subject_leaves_existing_lessons_unchanged(schedule_case, subject):
    assert_created(schedule_case, create(schedule_case))
    before = snapshot(schedule_case)
    response = create(schedule_case, start="13:00", end="14:00", subject=subject)
    assert response.status_code == 422, response.text
    assert snapshot(schedule_case) == before


def test_t4_missing_status_defaults_to_scheduled(schedule_case):
    assert_created(schedule_case, create(schedule_case), status="scheduled")


def test_t5_missing_location_and_link_have_documented_defaults(schedule_case):
    assert_created(schedule_case, create(schedule_case), location="", meeting_url=None)


def test_t6_reversed_interval_returns_detail_without_changes(schedule_case):
    assert_created(schedule_case, create(schedule_case))
    before = snapshot(schedule_case)
    response = create(schedule_case, start="15:00", end="14:00")
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert isinstance(detail, str)
    assert "окончание" in detail.casefold() and "позже" in detail.casefold()
    assert snapshot(schedule_case) == before


def test_t7_explicit_fields_survive_detail_read_and_new_session(schedule_case):
    case = schedule_case
    fields = {
        "student_id": case["second_student_id"],
        "subject": "Геометрия",
        "topic": "Треугольники",
        "status": "completed_unpaid",
        "location": "Кабинет 12",
        "meeting_url": "https://example.test/lesson",
    }
    before = snapshot(case)
    response = create(case, start="13:15", end="14:00", **fields)
    lesson = assert_created(case, response, **fields)
    after = snapshot(case)
    assert len(after) == len(before) + 1
    saved = next(row for row in after if row.id == lesson["id"])
    assert saved.start_at.strftime("%Y-%m-%d %H:%M") == "2026-11-10 13:15"
    assert saved.end_at.strftime("%Y-%m-%d %H:%M") == "2026-11-10 14:00"
    detail = case["client"].get(f"/api/lessons/{lesson['id']}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["lesson"] == lesson
