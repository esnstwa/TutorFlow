"""HTTP interval checks added after review of the frozen Mills experiment."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app.models import Lesson
from tests.test_schedule_pz02 import lesson_payload, schedule_case


@pytest.mark.parametrize("endpoint", ["create", "detail"])
def test_lesson_response_preserves_the_saved_interval(schedule_case, endpoint):
    case = schedule_case
    moscow = ZoneInfo("Europe/Moscow")
    expected = {
        "start_at": datetime(2026, 11, 10, 13, 15, tzinfo=moscow),
        "end_at": datetime(2026, 11, 10, 14, 0, tzinfo=moscow),
    }
    payload = lesson_payload(case["active_student_id"], start="13:15", end="14:00")
    response = case["client"].post("/api/lessons", json=payload)
    assert response.status_code == 200, response.text
    lesson_id = response.json()["lesson"]["id"]
    if endpoint == "detail":
        response = case["client"].get(f"/api/lessons/{lesson_id}")
        assert response.status_code == 200, response.text
    lesson = response.json()["lesson"]

    with case["session_factory"]() as db:
        saved = db.get(Lesson, lesson_id)
        assert saved is not None
        for field, expected_local in expected.items():
            context = f"{endpoint}.{field}"
            stored = getattr(saved, field)
            if stored.utcoffset() is None:
                # The SQLite fixture stores Moscow wall time without a UTC offset.
                stored = stored.replace(tzinfo=moscow)
            actual = datetime.fromisoformat(lesson[field])
            assert actual.utcoffset() is not None, f"{context} lacks a UTC offset"

            expected_utc = expected_local.astimezone(timezone.utc)
            stored_utc = stored.astimezone(timezone.utc)
            actual_utc = actual.astimezone(timezone.utc)
            assert stored_utc == expected_utc, f"{context} stored interval"
            assert actual_utc == expected_utc == stored_utc, context
